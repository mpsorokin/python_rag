from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Body, Request

from app.api.docs import errors
from app.api.pagination import Page, PageParams
from app.db.session import Session
from app.modules.audit.dependencies import audit_denials
from app.modules.auth.dependencies import CurrentUser
from app.modules.workspaces import repository, service
from app.modules.workspaces.dependencies import (
    AdminContext,
    AdminWriteContext,
    OwnerWriteContext,
    ViewerContext,
)
from app.modules.workspaces.errors import AlreadyMemberError, LastOwnerError, WorkspaceNotFoundError
from app.modules.workspaces.recipients import configured_recipients
from app.modules.workspaces.schemas import (
    MemberCreate,
    MemberPatch,
    MemberResponse,
    WorkspaceCreate,
    WorkspacePatch,
    WorkspaceResponse,
)
from app.providers.storage.base import discard_files
from app.providers.storage.dependencies import Storage
from app.rag.embeddings import Embeddings

router = APIRouter(prefix="/workspaces", tags=["Workspaces"])


@router.post("", status_code=HTTPStatus.CREATED, summary="Создать пространство")
async def create_workspace(
    body: WorkspaceCreate,
    user: CurrentUser,
    request: Request,
    session: Session,
    embeddings: Embeddings,
) -> WorkspaceResponse:
    """Создаёт пространство. Текущий пользователь становится владельцем.

    Пример — `{"name":"Справочник"}`
    """
    recipients = configured_recipients(request.app.state.settings)
    return await service.create_workspace(session, user.id, body, embeddings.model_name, recipients)


@router.get("", summary="Мои пространства")
async def list_workspaces(
    user: CurrentUser, session: Session, params: PageParams
) -> Page[WorkspaceResponse]:
    """Возвращает только пространства текущего пользователя.

    Пример — `GET /api/v1/workspaces?page=1&page_size=10`
    """
    return await service.list_workspaces(session, user.id, params)


@router.get(
    "/{workspace_id}", summary="Сведения о пространстве", responses=errors(WorkspaceNotFoundError)
)
async def get_workspace(ctx: ViewerContext, session: Session) -> WorkspaceResponse:
    """Возвращает роль, настройки и версию индекса.

    Пример — `GET /api/v1/workspaces/{workspace_id}`
    """
    workspace = await repository.get_workspace(session, ctx)
    return WorkspaceResponse.from_workspace(workspace, ctx.role)


@router.patch(
    "/{workspace_id}",
    summary="Изменить название или настройки",
    dependencies=[audit_denials("workspace.update")],
    responses=errors(403, WorkspaceNotFoundError),
)
async def update_workspace(
    body: Annotated[WorkspacePatch, Body(min_length=1)],
    ctx: OwnerWriteContext,
    user: CurrentUser,
    session: Session,
) -> WorkspaceResponse:
    """Владелец меняет только переданные поля. Настройки разбиения применятся при следующей
    индексации. `data_recipients` заменяет список компаний, которым можно отправлять текст.

    Пример — `{"settings":{"search_mode":"hybrid"}}`
    """
    return await service.update_workspace(session, user.id, ctx, body)


@router.delete(
    "/{workspace_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Удалить пространство",
    dependencies=[audit_denials("workspace.delete")],
    responses=errors(403, WorkspaceNotFoundError),
)
async def delete_workspace(
    ctx: OwnerWriteContext,
    user: CurrentUser,
    session: Session,
    storage: Storage,
    background: BackgroundTasks,
) -> None:
    """Владелец удаляет пространство со всеми документами и чатами. Файлы очищаются в фоне.

    Пример — `DELETE /api/v1/workspaces/{workspace_id}`
    """
    await service.delete_workspace(session, user.id, ctx)
    background.add_task(discard_files, storage, f"{ctx.workspace_id}/")


@router.get(
    "/{workspace_id}/members",
    summary="Список участников",
    responses=errors(403, WorkspaceNotFoundError),
)
async def list_members(
    ctx: AdminContext, session: Session, params: PageParams
) -> Page[MemberResponse]:
    """Администратор или владелец получает список участников с ролями.

    Пример — `GET /api/v1/workspaces/{workspace_id}/members?page=1`
    """
    return await repository.list_members(session, ctx, params)


@router.post(
    "/{workspace_id}/members",
    status_code=HTTPStatus.CREATED,
    summary="Добавить участника",
    dependencies=[audit_denials("member.add")],
    responses=errors(403, WorkspaceNotFoundError, AlreadyMemberError),
)
async def add_member(
    body: MemberCreate, ctx: AdminWriteContext, user: CurrentUser, session: Session
) -> MemberResponse:
    """Добавляет пользователя с подтверждённым email. Остальным отправьте приглашение. Только
    владелец может выдать роль owner.

    Пример — `{"email":"reader@example.com","role":"viewer"}`
    """
    return await service.add_member(session, user.id, ctx, body)


@router.patch(
    "/{workspace_id}/members/{user_id}",
    summary="Изменить роль",
    dependencies=[audit_denials("member.role")],
    responses=errors(403, WorkspaceNotFoundError, LastOwnerError),
)
async def change_role(
    user_id: UUID, body: MemberPatch, ctx: AdminWriteContext, user: CurrentUser, session: Session
) -> MemberResponse:
    """Меняет роль участника. В пространстве должен остаться хотя бы один владелец.

    Пример — `{"role":"member"}`
    """
    return await service.change_member(session, user.id, ctx, user_id, body.role)


@router.delete(
    "/{workspace_id}/members/{user_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Удалить участника",
    dependencies=[audit_denials("member.remove")],
    responses=errors(403, WorkspaceNotFoundError, LastOwnerError),
)
async def remove_member(
    user_id: UUID, ctx: AdminWriteContext, user: CurrentUser, session: Session
) -> None:
    """Отзывает доступ к пространству. Удалить последнего владельца нельзя.

    Пример — `DELETE /api/v1/workspaces/{workspace_id}/members/{user_id}`
    """
    await service.change_member(session, user.id, ctx, user_id, None)
