from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, Select, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.pagination import Page, Pagination, paginate
from app.modules.documents.errors import DocumentNotFoundError
from app.modules.documents.models import (
    FINAL_STATUSES,
    Document,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
    JobStatus,
)
from app.modules.documents.schemas import (
    ChunkResponse,
    DocumentResponse,
    DocumentStatusResponse,
    JobError,
)
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Workspace
from app.providers.cache import keys
from app.providers.cache.base import Cache


async def insert_document(session: AsyncSession, ctx: WorkspaceContext, document: Document) -> bool:
    """Return False if the workspace already has this file, even in a concurrent request."""
    inserted = await session.scalar(
        insert(Document)
        .values(
            id=document.id,
            workspace_id=ctx.workspace_id,
            filename=document.filename,
            format=document.format,
            size_bytes=document.size_bytes,
            sha256=document.sha256,
            uploaded_by=document.uploaded_by,
        )
        .on_conflict_do_nothing(index_elements=[Document.workspace_id, Document.sha256])
        .returning(Document.id)
    )
    return inserted is not None


async def lock_quota(session: AsyncSession, ctx: WorkspaceContext) -> None:
    """Serialize uploads to one workspace without blocking readers of its row."""
    await session.execute(
        select(Workspace.id).where(Workspace.id == ctx.workspace_id).with_for_update(key_share=True)
    )


async def stored_files(session: AsyncSession, ctx: WorkspaceContext) -> tuple[int, int]:
    """Number and total size. Versions of a document share one file."""
    row = await session.execute(
        select(func.count(), func.coalesce(func.sum(Document.size_bytes), 0)).where(
            Document.workspace_id == ctx.workspace_id
        )
    )
    count, size = row.one()
    return count, int(size)


async def find_duplicate(session: AsyncSession, ctx: WorkspaceContext, sha256: str) -> UUID | None:
    return await session.scalar(
        select(Document.id).where(
            Document.workspace_id == ctx.workspace_id, Document.sha256 == sha256
        )
    )


async def list_documents(
    session: AsyncSession, ctx: WorkspaceContext, params: Pagination
) -> Page[DocumentResponse]:
    query = _documents(ctx).order_by(Document.created_at.desc(), Document.id)
    return await paginate(session, query, params, DocumentResponse)


async def get_document(
    session: AsyncSession, ctx: WorkspaceContext, document_id: UUID
) -> DocumentResponse:
    result = await session.execute(_documents(ctx).where(Document.id == document_id))
    row = result.mappings().one_or_none()
    if row is None:
        raise DocumentNotFoundError
    return DocumentResponse.model_validate(row)


async def get_status(
    session: AsyncSession, ctx: WorkspaceContext, document_id: UUID, cache: Cache
) -> DocumentStatusResponse:
    result = await session.execute(
        select(IngestionJob, DocumentVersion.number, _searchable())
        .join(DocumentVersion, DocumentVersion.id == IngestionJob.document_version_id)
        .join(Document, Document.id == IngestionJob.document_id)
        .where(Document.workspace_id == ctx.workspace_id, Document.id == document_id)
        .order_by(DocumentVersion.number.desc())
        .limit(1)
    )
    row = result.one_or_none()
    if row is None:
        raise DocumentNotFoundError
    job, version, searchable = row
    progress = job.progress
    if job.status == JobStatus.EMBEDDING:
        raw = await cache.get(keys.progress(job.id, job.attempts))
        if raw and len(raw) <= 3 and raw.isdigit() and progress < int(raw) < 100:
            progress = int(raw)
    error = None
    if job.error_code is not None:
        error = JobError(code=job.error_code, message=job.error_message or "")
    return DocumentStatusResponse(
        document_id=document_id,
        job_id=job.id,
        version=version,
        status=job.status,
        progress=progress,
        searchable=searchable,
        error=error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


async def list_chunks(
    session: AsyncSession, ctx: WorkspaceContext, document_id: UUID, params: Pagination
) -> Page[ChunkResponse]:
    query = (
        select(
            DocumentChunk.id,
            DocumentChunk.chunk_index,
            DocumentChunk.content,
            DocumentChunk.token_count,
            DocumentChunk.page_number,
            DocumentChunk.section_title,
            DocumentChunk.extra.label("metadata"),
        )
        .join(Document, Document.current_version_id == DocumentChunk.document_version_id)
        .where(Document.workspace_id == ctx.workspace_id, Document.id == document_id)
        .order_by(DocumentChunk.chunk_index)
    )
    return await paginate(session, query, params, ChunkResponse)


async def lock_document(session: AsyncSession, ctx: WorkspaceContext, document_id: UUID) -> None:
    """Serialize reindexing, publishing and deletion of one document."""
    locked = await session.scalar(
        select(Document.id)
        .where(Document.workspace_id == ctx.workspace_id, Document.id == document_id)
        .with_for_update()
    )
    if locked is None:
        raise DocumentNotFoundError


async def latest_version(
    session: AsyncSession, ctx: WorkspaceContext, document_id: UUID
) -> DocumentVersion:
    version = await session.scalar(
        select(DocumentVersion)
        .where(
            DocumentVersion.workspace_id == ctx.workspace_id,
            DocumentVersion.document_id == document_id,
        )
        .order_by(DocumentVersion.number.desc())
        .limit(1)
    )
    if version is None:
        raise DocumentNotFoundError
    return version


async def supersede_active_job(
    session: AsyncSession, ctx: WorkspaceContext, document_id: UUID
) -> None:
    superseded_version = await session.scalar(
        update(IngestionJob)
        .where(
            IngestionJob.workspace_id == ctx.workspace_id,
            IngestionJob.document_id == document_id,
            IngestionJob.status.not_in(FINAL_STATUSES),
        )
        .values(
            status=JobStatus.FAILED,
            locked_until=None,
            retry_at=None,
            error_code="superseded",
            error_message="Superseded by a newer indexing job",
            finished_at=datetime.now(UTC),
        )
        .returning(IngestionJob.document_version_id)
    )
    if superseded_version is not None:
        await session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_version_id == superseded_version)
        )


async def delete_document(session: AsyncSession, ctx: WorkspaceContext, document_id: UUID) -> None:
    deleted = await session.scalar(
        delete(Document)
        .where(Document.workspace_id == ctx.workspace_id, Document.id == document_id)
        .returning(Document.id)
    )
    if deleted is None:
        raise DocumentNotFoundError


def _searchable() -> ColumnElement[bool]:
    return (
        select(DocumentChunk.id)
        .join(Workspace, Workspace.id == DocumentChunk.workspace_id)
        .where(
            DocumentChunk.document_version_id == Document.current_version_id,
            DocumentChunk.embedding_model == Workspace.embedding_model,
            DocumentChunk.embedding.is_not(None),
        )
        .exists()
        .label("searchable")
    )


def _documents(ctx: WorkspaceContext) -> Select[*tuple[object, ...]]:
    latest = (
        select(DocumentVersion.id)
        .where(DocumentVersion.document_id == Document.id)
        .order_by(DocumentVersion.number.desc())
        .limit(1)
        .correlate(Document)
        .scalar_subquery()
    )
    return (
        select(
            Document.id,
            Document.workspace_id,
            Document.filename,
            Document.format,
            Document.size_bytes,
            Document.sha256,
            Document.uploaded_by,
            Document.created_at,
            IngestionJob.status,
            _searchable(),
        )
        .join(IngestionJob, IngestionJob.document_version_id == latest)
        .where(Document.workspace_id == ctx.workspace_id)
    )
