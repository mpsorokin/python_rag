from uuid import UUID

from sqlalchemy import select, update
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


async def bump_index_version(session: AsyncSession, ctx: WorkspaceContext) -> None:
    """Any change of searchable content makes cached search results obsolete."""
    await session.execute(
        update(Workspace)
        .where(Workspace.id == ctx.workspace_id)
        .values(index_version=Workspace.index_version + 1)
    )


async def list_members(
    session: AsyncSession, ctx: WorkspaceContext, params: Pagination
) -> Page[MemberResponse]:
    query = (
        select(
            WorkspaceMember.user_id,
            User.email,
            User.email_verified_at.is_not(None).label("email_verified"),
            WorkspaceMember.role,
        )
        .join(User)
        .where(WorkspaceMember.workspace_id == ctx.workspace_id)
        .order_by(WorkspaceMember.created_at, WorkspaceMember.user_id)
    )
    return await paginate(session, query, params, MemberResponse)


async def get_member(
    session: AsyncSession, ctx: WorkspaceContext, user_id: UUID
) -> tuple[WorkspaceMember, str, bool]:
    result = await session.execute(
        select(WorkspaceMember, User.email, User.email_verified_at.is_not(None))
        .join(User)
        .where(WorkspaceMember.workspace_id == ctx.workspace_id, WorkspaceMember.user_id == user_id)
    )
    row = result.one_or_none()
    if row is None:
        raise MemberNotFoundError("Member not found")
    return row[0], row[1], row[2]


async def has_other_owner(session: AsyncSession, ctx: WorkspaceContext, user_id: UUID) -> bool:
    """A blocked owner cannot act. Call it under the lock of the workspace."""
    return bool(
        await session.scalar(
            select(
                select(WorkspaceMember)
                .join(User)
                .where(
                    WorkspaceMember.workspace_id == ctx.workspace_id,
                    WorkspaceMember.user_id != user_id,
                    WorkspaceMember.role == Role.OWNER,
                    User.blocked_at.is_(None),
                )
                .exists()
            )
        )
    )
