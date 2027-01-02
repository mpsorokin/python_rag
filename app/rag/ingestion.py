"""Turn an uploaded file into searchable chunks. Independent of what starts the job."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import batched
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import AppError
from app.modules.documents.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
    JobStatus,
)
from app.modules.workspaces.models import Workspace
from app.providers.cache import keys
from app.providers.cache.base import Cache
from app.providers.embeddings.base import ModelMismatchError, TransientEmbeddingError
from app.providers.storage.base import FileStorage, StorageUnavailableError
from app.rag import jobs
from app.rag.chunking.base import Chunk
from app.rag.chunking.registry import create_chunker
from app.rag.embeddings import EmbeddingService
from app.rag.errors import IngestionError
from app.rag.loaders.base import Block, DocumentFormat
from app.rag.loaders.registry import LOADERS
from app.rag.normalization import normalize_blocks
from app.rag.tokens import count_tokens

logger = logging.getLogger(__name__)

# Tiny chunk sizes are valid, but a large file would turn into millions of rows.
MAX_CHUNKS = 50_000
_INSERT_BATCH = 256


class IngestionService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: FileStorage,
        embeddings: EmbeddingService,
        *,
        cache: Cache | None = None,
    ) -> None:
        self._sessions = session_factory
        self._storage = storage
        self._embeddings = embeddings
        self._cache = cache

    async def run(self, job_id: UUID) -> None:
        async with self._sessions.begin() as session:
            job = await jobs.claim(session, job_id)
        if job is None:
            return

        try:
            if job.attempts > jobs.MAX_ATTEMPTS:
                await self._fail(job, "retry_limit", "Repeated interruption during indexing")
                return
            async with jobs.renew_lease(self._sessions, job):
                await self._attempt(job)
        except jobs.JobAbandonedError:
            logger.info("ingestion_abandoned", extra={"job_id": job_id})

    async def _attempt(self, job: IngestionJob) -> None:
        try:
            await self._progress(job, job.progress)
            await self.stage(job)
            await self._publish(job)
        except jobs.JobAbandonedError:
            raise
        except (
            TransientEmbeddingError,
            StorageUnavailableError,
            InterfaceError,
            OperationalError,
            ConnectionError,
            TimeoutError,
        ) as exc:
            if job.attempts < jobs.MAX_ATTEMPTS:
                delay = exc.retry_after if isinstance(exc, TransientEmbeddingError) else 0
                async with self._sessions.begin() as session:
                    await jobs.defer(session, job, delay)
                logger.warning(
                    "ingestion_deferred", extra={"job_id": job.id, "attempt": job.attempts}
                )
            elif isinstance(exc, AppError):
                await self._fail(job, exc.code, exc.message)
            else:
                await self._fail(job, "retry_limit", "Repeated interruption during indexing")
        except AppError as exc:
            await self._fail(job, exc.code, exc.message)
        except Exception:
            logger.exception("ingestion_crashed", extra={"job_id": job.id})
            await self._fail(job, "internal_error", "Internal error during processing")

    async def _publish(self, job: IngestionJob) -> None:
        async with self._sessions.begin() as session:
            # Lock order everywhere: workspace, document, job.
            updated = await session.scalar(
                update(Workspace)
                .where(
                    Workspace.id == job.workspace_id,
                    Workspace.embedding_model == self._embeddings.model_name,
                )
                .values(index_version=Workspace.index_version + 1)
                .returning(Workspace.id)
            )
            if updated is None:
                raise ModelMismatchError
            await publish_version(session, job)
        await self._progress(job, 100)
        logger.info("ingestion_finished", extra={"job_id": job.id})

    async def stage(self, job: IngestionJob, *, changing_model: bool = False) -> None:
        """Build a version in bounded batches. Only publication makes it searchable."""
        version, file_format, model = await self._load_version(job)
        if not changing_model:
            self._embeddings.check_model(model)

        count = job.chunk_count
        if count is None:
            data = await self._storage.get(version.storage_key)
            blocks = await asyncio.to_thread(_extract, file_format, data)
            await self._advance(job, JobStatus.CHUNKING, 30)
            chunks = await asyncio.to_thread(_split, version, blocks, file_format)
            await self._store_chunks(job, chunks)
            count = len(chunks)

        # Only set chunk_count after all text batches have committed. From here a
        # new worker can continue without fetching or parsing the file again.
        await self._advance(job, JobStatus.EMBEDDING, max(40, job.progress), chunk_count=count)
        await self._embed_missing(job, count)
        await self._advance(job, JobStatus.PUBLISHING, 95)

    async def _load_version(self, job: IngestionJob) -> tuple[DocumentVersion, DocumentFormat, str]:
        async with self._sessions() as session:
            result = await session.execute(
                select(DocumentVersion, Document.format, Workspace.embedding_model)
                .join(Document, Document.id == DocumentVersion.document_id)
                .join(Workspace, Workspace.id == Document.workspace_id)
                .where(DocumentVersion.id == job.document_version_id)
            )
            row = result.one_or_none()
        if row is None:
            raise jobs.JobAbandonedError
        return row[0], row[1], row[2]

    async def _advance(
        self, job: IngestionJob, status: JobStatus, progress: int, **values: Any
    ) -> None:
        async with self._sessions.begin() as session:
            await jobs.advance(session, job, status=status, progress=progress, **values)
        await self._progress(job, progress)

    async def _progress(self, job: IngestionJob, progress: int) -> None:
        if self._cache is not None:
            await self._cache.set(
                keys.progress(job.id, job.attempts), str(progress).encode(), keys.PROGRESS_TTL
            )

    async def _store_chunks(self, job: IngestionJob, chunks: Sequence[Chunk]) -> None:
        statement = insert(DocumentChunk).on_conflict_do_nothing(
            index_elements=[DocumentChunk.document_version_id, DocumentChunk.chunk_index]
        )
        for batch in batched(enumerate(chunks), _INSERT_BATCH):
            rows = [_chunk_row(job, index, chunk) for index, chunk in batch]
            async with self._sessions.begin() as session:
                await _lock_document(session, job)
                await jobs.lock_attempt(session, job)
                await session.execute(statement, rows)

    async def _embed_missing(self, job: IngestionJob, total: int) -> None:
        model = self._embeddings.model_name
        cursor = -1
        while True:
            async with self._sessions() as session:
                rows = (
                    await session.execute(
                        select(DocumentChunk.id, DocumentChunk.content, DocumentChunk.chunk_index)
                        .where(
                            DocumentChunk.document_version_id == job.document_version_id,
                            DocumentChunk.chunk_index > cursor,
                            DocumentChunk.embedding_model.is_distinct_from(model),
                        )
                        .order_by(DocumentChunk.chunk_index)
                        .limit(_INSERT_BATCH)
                    )
                ).all()
            if not rows:
                break
            vectors = await self._embeddings.embed_documents(
                job.workspace_id, [row.content for row in rows]
            )
            values = [
                {"id": row.id, "embedding": vector, "embedding_model": model}
                for row, vector in zip(rows, vectors, strict=True)
            ]
            cursor = rows[-1].chunk_index
            async with self._sessions.begin() as session:
                await _lock_document(session, job)
                await jobs.lock_attempt(session, job)
                await session.execute(update(DocumentChunk), values)
            await self._progress(job, 40 + 50 * (cursor + 1) // total)

    async def _fail(self, job: IngestionJob, code: str, message: str) -> None:
        async with self._sessions.begin() as session:
            progress = await fail_version(session, job, code, message)
        if progress is None:
            raise jobs.JobAbandonedError
        await self._progress(job, progress)
        logger.warning("ingestion_failed", extra={"job_id": job.id, "code": code})


async def publish_version(session: AsyncSession, job: IngestionJob) -> None:
    await _lock_document(session, job)
    await jobs.advance(
        session,
        job,
        locked_until=None,
        status=JobStatus.READY,
        progress=100,
        finished_at=datetime.now(UTC),
    )
    await session.execute(
        update(Document)
        .where(Document.id == job.document_id)
        .values(current_version_id=job.document_version_id)
    )
    await session.execute(
        delete(DocumentChunk).where(
            DocumentChunk.document_id == job.document_id,
            DocumentChunk.document_version_id != job.document_version_id,
        )
    )


async def fail_version(
    session: AsyncSession, job: IngestionJob, code: str, message: str
) -> int | None:
    progress = await session.scalar(
        update(IngestionJob)
        .where(jobs.owned(job))
        .values(
            status=JobStatus.FAILED,
            locked_until=None,
            error_code=code,
            error_message=message,
            finished_at=datetime.now(UTC),
        )
        .returning(IngestionJob.progress)
    )
    if progress is not None:
        await session.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_version_id == job.document_version_id
            )
        )
    return progress


async def _lock_document(session: AsyncSession, job: IngestionJob) -> None:
    locked = await session.scalar(
        select(Document.id).where(Document.id == job.document_id).with_for_update()
    )
    if locked is None:
        raise jobs.JobAbandonedError


def _extract(file_format: DocumentFormat, data: bytes) -> list[Block]:
    blocks = normalize_blocks(LOADERS[file_format](data))
    if not blocks:
        raise IngestionError("empty_document", "The document contains no text")
    return blocks


def _split(
    version: DocumentVersion, blocks: list[Block], file_format: DocumentFormat | None = None
) -> list[Chunk]:
    if file_format == DocumentFormat.CSV:
        rows = []
        for block in blocks:
            tokens = count_tokens(block.text)
            if tokens > version.chunk_size:
                raise IngestionError("row_too_large", "Increase chunk_size to fit the CSV row")
            rows.append(Chunk(block.text, tokens, section_title=block.section_path[0]))
        return rows
    chunker = create_chunker(version.chunk_strategy, version.chunk_size, version.chunk_overlap)
    chunks: list[Chunk] = []
    for chunk in chunker.split(blocks):
        if len(chunks) == MAX_CHUNKS:
            raise IngestionError(
                "too_many_chunks",
                "The document splits into too many chunks. Increase chunk_size "
                "or reduce chunk_overlap",
            )
        chunks.append(chunk)
    return chunks


def _chunk_row(job: IngestionJob, index: int, chunk: Chunk) -> dict[str, Any]:
    spans_pages = chunk.page_end is not None and chunk.page_end != chunk.page
    return {
        "workspace_id": job.workspace_id,
        "document_id": job.document_id,
        "document_version_id": job.document_version_id,
        "chunk_index": index,
        "content": chunk.content,
        "token_count": chunk.token_count,
        "page_number": chunk.page,
        "section_title": chunk.section_title,
        "extra": {"page_end": chunk.page_end} if spans_pages else {},
    }
