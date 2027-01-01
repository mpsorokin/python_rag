from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.pagination import Page, Pagination, paginate
from app.modules.auth.models import User
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.errors import MemberNotFoundError, WorkspaceNotFoundError
from app.modules.workspaces.models import Role, Workspace, WorkspaceMember
from app.modules.workspaces.schemas import MemberResponse


async def get_workspace(session: AsyncSession, ctx: WorkspaceContext) -> Workspace:
    workspace = await session.get(Workspace, ctx.workspace_id)
    if workspace is None:
        raise WorkspaceNotFoundError
    return workspace


async def list_members(
    session: AsyncSession, ctx: WorkspaceContext, params: Pagination
) -> Page[MemberResponse]:
    query = (
        select(WorkspaceMember.user_id, User.email, WorkspaceMember.role)
        .join(User)
        .where(WorkspaceMember.workspace_id == ctx.workspace_id)
        .order_by(WorkspaceMember.created_at, WorkspaceMember.user_id)
    )
    return await paginate(session, query, params, MemberResponse)


async def get_member(
    session: AsyncSession, ctx: WorkspaceContext, user_id: UUID
) -> tuple[WorkspaceMember, str]:
    result = await session.execute(
        select(WorkspaceMember, User.email)
        .join(User)
        .where(WorkspaceMember.workspace_id == ctx.workspace_id, WorkspaceMember.user_id == user_id)
    )
    row = result.one_or_none()
    if row is None:
        raise MemberNotFoundError("Участник не найден")
    return row[0], row[1]


async def count_owners(session: AsyncSession, ctx: WorkspaceContext) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == ctx.workspace_id, WorkspaceMember.role == Role.OWNER
            )
        )
        or 0
    )
