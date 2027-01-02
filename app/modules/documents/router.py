from http import HTTPStatus
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request

from app.api.pagination import Page, PageParams
from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.documents import repository, service
from app.modules.documents.dependencies import (
    DocumentAdminContext,
    DocumentViewerContext,
    JobDispatcher,
)
from app.modules.documents.schemas import ChunkResponse, DocumentResponse, DocumentStatusResponse
from app.modules.documents.uploads import MAX_FILE_BYTES, MULTIPART_OVERHEAD, receive_file
from app.modules.workspaces.dependencies import MemberContext, ViewerContext
from app.providers.cache.base import RequestCache
from app.providers.storage.base import discard_files
from app.providers.storage.dependencies import Storage

router = APIRouter(tags=["Documents"])

# The endpoint reads the body itself, so the schema has to be declared by hand.
_UPLOAD_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


@router.post(
    "/workspaces/{workspace_id}/documents",
    status_code=HTTPStatus.ACCEPTED,
    summary="Загрузить документ",
    description="TXT, Markdown, PDF, DOCX или HTML до 25 МБ. Обработка идёт в фоне.",
    openapi_extra=_UPLOAD_BODY,
    # The parser stops a little earlier with a more helpful error.
    max_body_size=MAX_FILE_BYTES + 2 * MULTIPART_OVERHEAD,
)
async def upload_document(
    request: Request,
    ctx: MemberContext,
    user: CurrentUser,
    session: Session,
    storage: Storage,
    dispatch: JobDispatcher,
    background: BackgroundTasks,
) -> DocumentResponse:
    # Do not hold a database connection while a slow client sends the file.
    await session.commit()
    async with receive_file(request) as upload:
        document, job_id = await service.create_document(
            session, storage, ctx, user.id, upload, request.app.state.settings
        )
    background.add_task(dispatch, job_id)
    return document


@router.get("/workspaces/{workspace_id}/documents", summary="Документы пространства")
async def list_documents(
    ctx: ViewerContext, session: Session, params: PageParams
) -> Page[DocumentResponse]:
    return await repository.list_documents(session, ctx, params)


@router.get("/documents/{document_id}", summary="Сведения о документе")
async def get_document(
    document_id: UUID, ctx: DocumentViewerContext, session: Session
) -> DocumentResponse:
    return await repository.get_document(session, ctx, document_id)


@router.delete(
    "/documents/{document_id}", status_code=HTTPStatus.NO_CONTENT, summary="Удалить документ"
)
async def delete_document(
    document_id: UUID,
    ctx: DocumentAdminContext,
    session: Session,
    storage: Storage,
    background: BackgroundTasks,
) -> None:
    await service.delete_document(session, ctx, document_id)
    background.add_task(discard_files, storage, service.document_prefix(ctx, document_id))


@router.post(
    "/documents/{document_id}/reindex",
    status_code=HTTPStatus.ACCEPTED,
    summary="Переиндексировать с текущими настройками пространства",
)
async def reindex_document(
    document_id: UUID,
    ctx: DocumentAdminContext,
    session: Session,
    dispatch: JobDispatcher,
    background: BackgroundTasks,
) -> DocumentResponse:
    document, job_id = await service.reindex_document(session, ctx, document_id)
    background.add_task(dispatch, job_id)
    return document


@router.get("/documents/{document_id}/chunks", summary="Фрагменты опубликованной версии")
async def list_chunks(
    document_id: UUID, ctx: DocumentViewerContext, session: Session, params: PageParams
) -> Page[ChunkResponse]:
    return await repository.list_chunks(session, ctx, document_id, params)


@router.get("/documents/{document_id}/status", summary="Ход последней индексации")
async def get_status(
    document_id: UUID, ctx: DocumentViewerContext, session: Session, cache: RequestCache
) -> DocumentStatusResponse:
    return await repository.get_status(session, ctx, document_id, cache)
