from uuid import UUID, uuid4

from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.pagination import Page, Pagination, paginate
from app.db.rls import identity
from app.modules.auth.models import User
from app.modules.workspaces import repository
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.errors import (
    AlreadyMemberError,
    ForbiddenError,
    LastOwnerError,
    MemberNotFoundError,
)
from app.modules.workspaces.models import Role, Workspace, WorkspaceMember
from app.modules.workspaces.schemas import (
    MemberCreate,
    MemberResponse,
    WorkspaceCreate,
    WorkspacePatch,
    WorkspaceResponse,
    WorkspaceSettings,
)


async def create_workspace(
    session: AsyncSession, user_id: UUID, body: WorkspaceCreate, embedding_model: str
) -> WorkspaceResponse:
    workspace = Workspace(
        id=uuid4(),
        name=body.name,
        settings=body.settings.model_dump(mode="json"),
        embedding_model=embedding_model,
    )
    if identity.get():
        await session.execute(
            text("SELECT set_config('kh.new_workspace', :id, true)"), {"id": str(workspace.id)}
        )
    session.add(workspace)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user_id, role=Role.OWNER))
    await session.commit()
    return WorkspaceResponse.from_workspace(workspace, Role.OWNER)


async def list_workspaces(
    session: AsyncSession, user_id: UUID, params: Pagination
) -> Page[WorkspaceResponse]:
    # The collection is scoped to the current user's memberships before pagination.
    query = (
        select(
            Workspace.id,
            Workspace.name,
            Workspace.settings,
            Workspace.embedding_model,
            Workspace.index_version,
            Workspace.created_at,
            WorkspaceMember.role,
        )
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id)
        .order_by(Workspace.created_at, Workspace.id)
    )
    return await paginate(session, query, params, WorkspaceResponse)


async def update_workspace(
    session: AsyncSession, ctx: WorkspaceContext, body: WorkspacePatch
) -> WorkspaceResponse:
    workspace = await repository.get_workspace(session, ctx)
    if "settings" in body:
        try:
            settings = WorkspaceSettings.model_validate({**workspace.settings, **body["settings"]})
        except ValidationError as exc:
            errors = [
                {**error, "loc": ("body", "settings", *error["loc"])}
                for error in exc.errors(include_input=False)
            ]
            raise RequestValidationError(errors) from exc
        workspace.settings = settings.model_dump(mode="json")
        workspace.settings_version += 1
    if "name" in body:
        workspace.name = body["name"]
    await session.commit()
    return WorkspaceResponse.from_workspace(workspace, ctx.role)


async def delete_workspace(session: AsyncSession, ctx: WorkspaceContext) -> None:
    await session.delete(await repository.get_workspace(session, ctx))
    await session.commit()


async def add_member(
    session: AsyncSession, ctx: WorkspaceContext, body: MemberCreate
) -> MemberResponse:
    if body.role == Role.OWNER and ctx.role != Role.OWNER:
        raise ForbiddenError
    user_id = await session.scalar(select(User.id).where(User.email == body.email))
    if user_id is None:
        raise MemberNotFoundError("The user is not registered")
    if await session.get(WorkspaceMember, (ctx.workspace_id, user_id)) is not None:
        raise AlreadyMemberError("The user is already a member of the workspace")
    session.add(WorkspaceMember(workspace_id=ctx.workspace_id, user_id=user_id, role=body.role))
    await session.commit()
    return MemberResponse(user_id=user_id, email=body.email, role=body.role)


async def change_member(
    session: AsyncSession, ctx: WorkspaceContext, user_id: UUID, role: Role | None
) -> MemberResponse:
    """A missing target role removes the membership. Both paths guard the last owner."""
    member, email = await repository.get_member(session, ctx, user_id)
    if Role.OWNER in (member.role, role) and ctx.role != Role.OWNER:
        raise ForbiddenError
    if (
        member.role == Role.OWNER
        and role != Role.OWNER
        and await repository.count_owners(session, ctx) <= 1
    ):
        raise LastOwnerError("The workspace must keep at least one owner")
    if role is None:
        await session.delete(member)
    else:
        member.role = role
    await session.commit()
    return MemberResponse(user_id=user_id, email=email, role=member.role)
