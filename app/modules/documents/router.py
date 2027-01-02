from http import HTTPStatus
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request

from app.api.docs import errors
from app.api.pagination import Page, PageParams
from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.documents import repository, service
from app.modules.documents.dependencies import (
    DocumentAdminContext,
    DocumentViewerContext,
    JobDispatcher,
)
from app.modules.documents.errors import (
    DocumentNotFoundError,
    DuplicateDocumentError,
    InvalidUploadError,
)
from app.modules.documents.schemas import ChunkResponse, DocumentResponse, DocumentStatusResponse
from app.modules.documents.uploads import MAX_FILE_BYTES, MULTIPART_OVERHEAD, receive_file
from app.modules.workspaces.dependencies import MemberContext, ViewerContext
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.providers.cache.base import RequestCache
from app.providers.storage.base import StorageUnavailableError, discard_files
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
    openapi_extra=_UPLOAD_BODY,
    # The parser stops a little earlier with a more helpful error.
    max_body_size=MAX_FILE_BYTES + 2 * MULTIPART_OVERHEAD,
    responses=errors(
        InvalidUploadError,
        403,
        WorkspaceNotFoundError,
        DuplicateDocumentError,
        413,
        415,
        StorageUnavailableError,
    ),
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
    """Участник загружает один файл TXT, Markdown, PDF, DOCX или HTML до 25 МБ. Ответ 202
    означает постановку в очередь.

    Пример — `multipart/form-data, file=@guide.md`
    """
    # Do not hold a database connection while a slow client sends the file.
    await session.commit()
    async with receive_file(request) as upload:
        document, job_id = await service.create_document(
            session, storage, ctx, user.id, upload, request.app.state.settings
        )
    background.add_task(dispatch, job_id)
    return document


@router.get(
    "/workspaces/{workspace_id}/documents",
    summary="Документы пространства",
    responses=errors(WorkspaceNotFoundError),
)
async def list_documents(
    ctx: ViewerContext, session: Session, params: PageParams
) -> Page[DocumentResponse]:
    """Показывает документы пространства, включая ещё не проиндексированные.

    Пример — `GET /api/v1/workspaces/{workspace_id}/documents?page=1`
    """
    return await repository.list_documents(session, ctx, params)


@router.get(
    "/documents/{document_id}",
    summary="Сведения о документе",
    responses=errors(DocumentNotFoundError),
)
async def get_document(
    document_id: UUID, ctx: DocumentViewerContext, session: Session
) -> DocumentResponse:
    """Возвращает метаданные файла и доступность для поиска.

    Пример — `GET /api/v1/documents/{document_id}`
    """
    return await repository.get_document(session, ctx, document_id)


@router.delete(
    "/documents/{document_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Удалить документ",
    responses=errors(403, DocumentNotFoundError),
)
async def delete_document(
    document_id: UUID,
    ctx: DocumentAdminContext,
    session: Session,
    storage: Storage,
    background: BackgroundTasks,
) -> None:
    """Администратор удаляет документ из поиска. Цитаты в истории сохраняются.

    Пример — `DELETE /api/v1/documents/{document_id}`
    """
    await service.delete_document(session, ctx, document_id)
    background.add_task(discard_files, storage, service.document_prefix(ctx, document_id))


@router.post(
    "/documents/{document_id}/reindex",
    status_code=HTTPStatus.ACCEPTED,
    summary="Переиндексировать с текущими настройками пространства",
    responses=errors(403, DocumentNotFoundError),
)
async def reindex_document(
    document_id: UUID,
    ctx: DocumentAdminContext,
    session: Session,
    dispatch: JobDispatcher,
    background: BackgroundTasks,
) -> DocumentResponse:
    """Создаёт новую версию из сохранённого файла. Старая доступна до публикации новой.

    Пример — `POST /api/v1/documents/{document_id}/reindex`
    """
    document, job_id = await service.reindex_document(session, ctx, document_id)
    background.add_task(dispatch, job_id)
    return document


@router.get(
    "/documents/{document_id}/chunks",
    summary="Фрагменты опубликованной версии",
    responses=errors(DocumentNotFoundError),
)
async def list_chunks(
    document_id: UUID, ctx: DocumentViewerContext, session: Session, params: PageParams
) -> Page[ChunkResponse]:
    """Возвращает фрагменты текущей опубликованной версии в порядке документа.

    Пример — `GET /api/v1/documents/{document_id}/chunks?page_size=10`
    """
    return await repository.list_chunks(session, ctx, document_id, params)


@router.get(
    "/documents/{document_id}/status",
    summary="Ход последней индексации",
    responses=errors(DocumentNotFoundError),
)
async def get_status(
    document_id: UUID, ctx: DocumentViewerContext, session: Session, cache: RequestCache
) -> DocumentStatusResponse:
    """Возвращает прогресс, номер версии и ошибку последнего задания. Для поиска проверяйте
    searchable.

    Пример — `GET /api/v1/documents/{document_id}/status`
    """
    return await repository.get_status(session, ctx, document_id, cache)
