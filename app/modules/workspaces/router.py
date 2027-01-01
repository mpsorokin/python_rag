from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Body

from app.api.pagination import Page, PageParams
from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.workspaces import repository, service
from app.modules.workspaces.dependencies import (
    AdminContext,
    AdminWriteContext,
    OwnerWriteContext,
    ViewerContext,
)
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
    body: WorkspaceCreate, user: CurrentUser, session: Session, embeddings: Embeddings
) -> WorkspaceResponse:
    return await service.create_workspace(session, user.id, body, embeddings.model_name)


@router.get("", summary="Мои пространства")
async def list_workspaces(
    user: CurrentUser, session: Session, params: PageParams
) -> Page[WorkspaceResponse]:
    return await service.list_workspaces(session, user.id, params)


@router.get("/{workspace_id}", summary="Сведения о пространстве")
async def get_workspace(ctx: ViewerContext, session: Session) -> WorkspaceResponse:
    workspace = await repository.get_workspace(session, ctx)
    return WorkspaceResponse.from_workspace(workspace, ctx.role)


@router.patch("/{workspace_id}", summary="Изменить название или настройки")
async def update_workspace(
    body: Annotated[WorkspacePatch, Body(min_length=1)], ctx: OwnerWriteContext, session: Session
) -> WorkspaceResponse:
    return await service.update_workspace(session, ctx, body)


@router.delete("/{workspace_id}", status_code=HTTPStatus.NO_CONTENT, summary="Удалить пространство")
async def delete_workspace(
    ctx: OwnerWriteContext, session: Session, storage: Storage, background: BackgroundTasks
) -> None:
    await service.delete_workspace(session, ctx)
    background.add_task(discard_files, storage, f"{ctx.workspace_id}/")


@router.get("/{workspace_id}/members", summary="Список участников")
async def list_members(
    ctx: AdminContext, session: Session, params: PageParams
) -> Page[MemberResponse]:
    return await repository.list_members(session, ctx, params)


@router.post(
    "/{workspace_id}/members", status_code=HTTPStatus.CREATED, summary="Добавить участника"
)
async def add_member(
    body: MemberCreate, ctx: AdminWriteContext, session: Session
) -> MemberResponse:
    return await service.add_member(session, ctx, body)


@router.patch("/{workspace_id}/members/{user_id}", summary="Изменить роль")
async def change_role(
    user_id: UUID, body: MemberPatch, ctx: AdminWriteContext, session: Session
) -> MemberResponse:
    return await service.change_member(session, ctx, user_id, body.role)


@router.delete(
    "/{workspace_id}/members/{user_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Удалить участника",
)
async def remove_member(user_id: UUID, ctx: AdminWriteContext, session: Session) -> None:
    await service.change_member(session, ctx, user_id, None)
