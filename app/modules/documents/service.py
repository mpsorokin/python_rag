from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents import repository
from app.modules.documents.errors import DuplicateDocumentError
from app.modules.documents.models import Document, DocumentVersion, IngestionJob
from app.modules.documents.schemas import DocumentResponse
from app.modules.documents.uploads import IncomingFile
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.modules.workspaces.repository import bump_index_version, get_workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.providers.storage.base import FileStorage, discard_files


async def create_document(
    session: AsyncSession,
    storage: FileStorage,
    ctx: WorkspaceContext,
    user_id: UUID | None,
    upload: IncomingFile,
) -> tuple[DocumentResponse, UUID]:
    """Store the file, then register it. Returns the document and its ingestion job."""
    duplicate = await repository.find_duplicate(session, ctx, upload.sha256)
    # Release the connection while the file is being sent to the storage.
    await session.commit()
    if duplicate is not None:
        raise DuplicateDocumentError(duplicate)

    document_id, version_id = uuid4(), uuid4()
    prefix = document_prefix(ctx, document_id)
    storage_key = f"{prefix}{version_id}"
    try:
        await storage.put(storage_key, upload.file)
        document = Document(
            id=document_id,
            filename=upload.filename,
            format=upload.format,
            size_bytes=upload.size,
            sha256=upload.sha256,
            uploaded_by=user_id,
        )
        try:
            inserted = await repository.insert_document(session, ctx, document)
        except IntegrityError as exc:
            # The workspace was deleted during the upload.
            raise WorkspaceNotFoundError from exc
        if not inserted:
            duplicate = await repository.find_duplicate(session, ctx, upload.sha256)
            raise DuplicateDocumentError(duplicate or document_id)
        job_id = await _add_version(session, ctx, document_id, version_id, 1, storage_key)
        response = await repository.get_document(session, ctx, document_id)
        await session.commit()
    except Exception:
        await discard_files(storage, prefix)
        raise
    return response, job_id


async def reindex_document(
    session: AsyncSession, ctx: WorkspaceContext, document_id: UUID
) -> tuple[DocumentResponse, UUID]:
    """Index the stored file again. The published version stays searchable meanwhile."""
    await repository.lock_document(session, ctx, document_id)
    await repository.supersede_active_job(session, ctx, document_id)
    previous = await repository.latest_version(session, ctx, document_id)
    job_id = await _add_version(
        session, ctx, document_id, uuid4(), previous.number + 1, previous.storage_key
    )
    response = await repository.get_document(session, ctx, document_id)
    await session.commit()
    return response, job_id


async def delete_document(session: AsyncSession, ctx: WorkspaceContext, document_id: UUID) -> None:
    # Publishing locks the workspace before the document. Keep the same order here.
    await bump_index_version(session, ctx)
    await repository.delete_document(session, ctx, document_id)
    await session.commit()


def document_prefix(ctx: WorkspaceContext, document_id: UUID) -> str:
    return f"{ctx.workspace_id}/{document_id}/"


async def _add_version(
    session: AsyncSession,
    ctx: WorkspaceContext,
    document_id: UUID,
    version_id: UUID,
    number: int,
    storage_key: str,
) -> UUID:
    workspace = await get_workspace(session, ctx)
    settings = WorkspaceSettings.model_validate(workspace.settings)
    session.add(
        DocumentVersion(
            id=version_id,
            workspace_id=ctx.workspace_id,
            document_id=document_id,
            number=number,
            storage_key=storage_key,
            chunk_strategy=settings.chunk_strategy,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )
    )
    await session.flush()
    job = IngestionJob(
        id=uuid4(),
        workspace_id=ctx.workspace_id,
        document_id=document_id,
        document_version_id=version_id,
    )
    session.add(job)
    await session.flush()
    return job.id
