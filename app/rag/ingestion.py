"""Turn an uploaded file into searchable chunks. Independent of what starts the job."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import batched
from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import AppError
from app.modules.documents.models import (
    FINAL_STATUSES,
    Document,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
    JobStatus,
)
from app.modules.workspaces.models import Workspace
from app.providers.embeddings.base import ModelMismatchError
from app.providers.storage.base import FileStorage
from app.rag.chunking.base import Chunk
from app.rag.chunking.registry import create_chunker
from app.rag.embeddings import EmbeddingService
from app.rag.errors import IngestionError
from app.rag.loaders.base import Block, DocumentFormat
from app.rag.loaders.registry import LOADERS
from app.rag.normalization import normalize_blocks

logger = logging.getLogger(__name__)

# Tiny chunk sizes are valid, but a large file would turn into millions of rows.
MAX_CHUNKS = 50_000
_INSERT_BATCH = 256


class _JobAbandonedError(Exception):
    """The job was superseded, or its document was deleted."""


class IngestionService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: FileStorage,
        embeddings: EmbeddingService,
        *,
        max_parallel: int = 2,
    ) -> None:
        self._sessions = session_factory
        self._storage = storage
        self._embeddings = embeddings
        # Parsing is CPU-bound and keeps whole files in memory.
        self._slots = asyncio.Semaphore(max_parallel)

    async def run(self, job_id: UUID) -> None:
        """Process a pending job. Any other job is left untouched, so repeats are harmless."""
        async with self._slots:
            try:
                await self._process(job_id)
            except _JobAbandonedError:
                logger.info("ingestion_abandoned", extra={"job_id": job_id})
            except AppError as exc:
                logger.warning("ingestion_failed", extra={"job_id": job_id, "code": exc.code})
                await self._fail(job_id, exc.code, exc.message)
            except Exception:
                logger.exception("ingestion_crashed", extra={"job_id": job_id})
                await self._fail(job_id, "internal_error", "Internal error during processing")

    async def _process(self, job_id: UUID) -> None:
        job = await self._claim(job_id)
        if job is None:
            return
        await self.stage(job)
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
        logger.info("ingestion_finished", extra={"job_id": job_id})

    async def stage(self, job: IngestionJob, *, changing_model: bool = False) -> None:
        """Build a version in bounded batches. Only publication makes it searchable."""
        version, file_format, model = await self._load_version(job)
        if not changing_model:
            self._embeddings.check_model(model)

        data = await self._storage.get(version.storage_key)
        blocks = await asyncio.to_thread(_extract, file_format, data)

        await self._advance(job.id, JobStatus.CHUNKING, progress=30)
        chunks = await asyncio.to_thread(_split, version, blocks)

        await self._advance(job.id, JobStatus.EMBEDDING, progress=40)
        await self._store_chunks(job, chunks)
        await self._advance(job.id, JobStatus.PUBLISHING, progress=95)

    async def _claim(self, job_id: UUID) -> IngestionJob | None:
        async with self._sessions.begin() as session:
            return await session.scalar(
                update(IngestionJob)
                .where(IngestionJob.id == job_id, IngestionJob.status == JobStatus.PENDING)
                .values(status=JobStatus.EXTRACTING, progress=10, started_at=datetime.now(UTC))
                .returning(IngestionJob)
            )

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
            raise _JobAbandonedError
        return row[0], row[1], row[2]

    async def _advance(self, job_id: UUID, status: JobStatus, progress: int) -> None:
        async with self._sessions.begin() as session:
            await _update_active_job(session, job_id, status=status, progress=progress)

    async def _store_chunks(self, job: IngestionJob, chunks: Sequence[Chunk]) -> None:
        """The rows stay invisible until the document points to this version."""
        for batch in batched(enumerate(chunks), _INSERT_BATCH):
            vectors = await self._embeddings.embed_documents(
                job.workspace_id, [chunk.content for _, chunk in batch]
            )
            rows = [
                {
                    **_chunk_row(job, index, chunk),
                    "embedding": vector,
                    "embedding_model": self._embeddings.model_name,
                }
                for (index, chunk), vector in zip(batch, vectors, strict=True)
            ]
            async with self._sessions.begin() as session:
                await _lock_document(session, job)
                await _update_active_job(
                    session, job.id, progress=40 + 50 * (batch[-1][0] + 1) // len(chunks)
                )
                await session.execute(insert(DocumentChunk), rows)

    async def _fail(self, job_id: UUID, code: str, message: str) -> None:
        async with self._sessions.begin() as session:
            await fail_version(session, job_id, code, message)


async def publish_version(session: AsyncSession, job: IngestionJob) -> None:
    await _lock_document(session, job)
    await _update_active_job(
        session,
        job.id,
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


async def fail_version(session: AsyncSession, job_id: UUID, code: str, message: str) -> None:
    failed_version = await session.scalar(
        update(IngestionJob)
        .where(IngestionJob.id == job_id, IngestionJob.status.not_in(FINAL_STATUSES))
        .values(
            status=JobStatus.FAILED,
            error_code=code,
            error_message=message,
            finished_at=datetime.now(UTC),
        )
        .returning(IngestionJob.document_version_id)
    )
    if failed_version is not None:
        await session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_version_id == failed_version)
        )


async def _lock_document(session: AsyncSession, job: IngestionJob) -> None:
    locked = await session.scalar(
        select(Document.id).where(Document.id == job.document_id).with_for_update()
    )
    if locked is None:
        raise _JobAbandonedError


async def _update_active_job(session: AsyncSession, job_id: UUID, **values: Any) -> None:
    updated = await session.scalar(
        update(IngestionJob)
        .where(IngestionJob.id == job_id, IngestionJob.status.not_in(FINAL_STATUSES))
        .values(**values)
        .returning(IngestionJob.id)
    )
    if updated is None:
        raise _JobAbandonedError


def _extract(file_format: DocumentFormat, data: bytes) -> list[Block]:
    blocks = normalize_blocks(LOADERS[file_format](data))
    if not blocks:
        raise IngestionError("empty_document", "The document contains no text")
    return blocks


def _split(version: DocumentVersion, blocks: list[Block]) -> list[Chunk]:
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
