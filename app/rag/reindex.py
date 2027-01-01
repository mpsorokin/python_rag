"""Rebuild all published versions before switching the workspace's model."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.documents.models import (
    FINAL_STATUSES,
    Document,
    DocumentVersion,
    IngestionJob,
    JobStatus,
)
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.modules.workspaces.models import Workspace
from app.providers.storage.base import FileStorage
from app.rag.embeddings import EmbeddingService
from app.rag.ingestion import IngestionService, fail_version, publish_version


async def _reserve(session: AsyncSession, workspace_id: UUID) -> tuple[int, list[IngestionJob]]:
    workspace = await session.get(Workspace, workspace_id, with_for_update=True)
    if workspace is None:
        raise WorkspaceNotFoundError
    current = await session.scalars(
        select(DocumentVersion)
        .join(Document, Document.current_version_id == DocumentVersion.id)
        .where(Document.workspace_id == workspace_id)
        .order_by(Document.id)
        .with_for_update(of=Document)
    )
    active = await session.scalar(
        select(IngestionJob.id)
        .where(
            IngestionJob.workspace_id == workspace_id,
            IngestionJob.status.not_in(FINAL_STATUSES),
        )
        .limit(1)
    )
    if active:
        raise RuntimeError("Wait for active indexing jobs to finish before switching models")
    # A failed reindex may already have taken current.number + 1.
    latest = await session.execute(
        select(DocumentVersion.document_id, func.max(DocumentVersion.number))
        .where(DocumentVersion.workspace_id == workspace_id)
        .group_by(DocumentVersion.document_id)
    )
    numbers = dict(latest.all())
    jobs = []
    for version in current:
        replacement = DocumentVersion(
            id=uuid4(),
            workspace_id=workspace_id,
            document_id=version.document_id,
            storage_key=version.storage_key,
            number=numbers[version.document_id] + 1,
            chunk_strategy=version.chunk_strategy,
            chunk_size=version.chunk_size,
            chunk_overlap=version.chunk_overlap,
        )
        session.add(replacement)
        jobs.append(
            IngestionJob(
                workspace_id=workspace_id,
                document_id=version.document_id,
                document_version_id=replacement.id,
                status=JobStatus.EXTRACTING,
                progress=10,
                started_at=datetime.now(UTC),
            )
        )
    await session.flush()
    session.add_all(jobs)
    return workspace.index_version, jobs


async def reindex_workspace(
    sessions: async_sessionmaker[AsyncSession],
    workspace_id: UUID,
    storage: FileStorage,
    embeddings: EmbeddingService,
) -> int:
    ingestion = IngestionService(sessions, storage, embeddings)
    async with sessions.begin() as session:
        index_version, jobs = await _reserve(session, workspace_id)
    try:
        for job in jobs:
            await ingestion.stage(job, changing_model=True)
        async with sessions.begin() as session:
            # Abort if a document was concurrently added, published or deleted.
            updated = await session.scalar(
                update(Workspace)
                .where(Workspace.id == workspace_id, Workspace.index_version == index_version)
                .values(embedding_model=embeddings.model_name, index_version=index_version + 1)
                .returning(Workspace.id)
            )
            if updated is None:
                raise RuntimeError("Workspace changed during reindexing")
            for job in jobs:
                await publish_version(session, job)
    except BaseException:
        async with sessions.begin() as session:
            for job in jobs:
                await fail_version(session, job.id, "reindex_aborted", "Workspace reindex aborted")
        raise
    return len(jobs)
