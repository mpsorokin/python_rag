from typing import Any
from uuid import UUID, uuid4

from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.pagination import Page, Pagination, paginate
from app.db import rls
from app.modules.audit.service import record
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
from app.providers.recipients import Recipient


async def create_workspace(
    session: AsyncSession,
    user_id: UUID,
    body: WorkspaceCreate,
    embedding_model: str,
    recipients: list[Recipient],
) -> WorkspaceResponse:
    workspace = Workspace(
        id=uuid4(),
        name=body.name,
        settings=body.settings.model_dump(mode="json"),
        data_recipients=_stored(
            recipients if body.data_recipients is None else body.data_recipients
        ),
        embedding_model=embedding_model,
    )
    await rls.enter_workspace(session, workspace.id)
    session.add(workspace)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user_id, role=Role.OWNER))
    await record(
        session,
        "workspace.create",
        actor_id=user_id,
        workspace_id=workspace.id,
        object_id=workspace.id,
        data_recipients=workspace.data_recipients,
    )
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
            Workspace.data_recipients,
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
    session: AsyncSession, actor_id: UUID, ctx: WorkspaceContext, body: WorkspacePatch
) -> WorkspaceResponse:
    workspace = await repository.get_workspace(session, ctx)
    changes: dict[str, Any] = {}
    if "settings" in body:
        try:
            settings = WorkspaceSettings.model_validate({**workspace.settings, **body["settings"]})
        except ValidationError as exc:
            errors = [
                {**error, "loc": ("body", "settings", *error["loc"])}
                for error in exc.errors(include_input=False)
            ]
            raise RequestValidationError(errors) from exc
        values = settings.model_dump(mode="json")
        changes = {
            key: value for key, value in values.items() if workspace.settings.get(key) != value
        }
        workspace.settings = values
        workspace.settings_version += 1
    if "data_recipients" in body:
        workspace.data_recipients = _stored(body["data_recipients"])
        changes["data_recipients"] = workspace.data_recipients
    if "name" in body:
        workspace.name = body["name"]
        # The name can be confidential. That it changed is enough.
        changes["name"] = "changed"
    await record(
        session,
        "workspace.update",
        actor_id=actor_id,
        workspace_id=workspace.id,
        object_id=workspace.id,
        changes=changes,
    )
    await session.commit()
    return WorkspaceResponse.from_workspace(workspace, ctx.role)


def _stored(recipients: list[Recipient]) -> list[str]:
    return sorted(set(recipients))


async def delete_workspace(session: AsyncSession, actor_id: UUID, ctx: WorkspaceContext) -> None:
    await record(
        session,
        "workspace.delete",
        actor_id=actor_id,
        workspace_id=ctx.workspace_id,
        object_id=ctx.workspace_id,
    )
    await session.delete(await repository.get_workspace(session, ctx))
    await session.commit()


async def add_member(
    session: AsyncSession, actor_id: UUID, ctx: WorkspaceContext, body: MemberCreate
) -> MemberResponse:
    """Only a verified address identifies a person. Anyone can register a foreign one."""
    if not ctx.role.can_grant(body.role):
        raise ForbiddenError
    user_id = await session.scalar(
        select(User.id).where(
            User.email == body.email,
            User.email_verified_at.is_not(None),
            User.blocked_at.is_(None),
        )
    )
    if user_id is None:
        raise MemberNotFoundError("No verified user with this address. Send an invitation")
    if await session.get(WorkspaceMember, (ctx.workspace_id, user_id)) is not None:
        raise AlreadyMemberError("The user is already a member of the workspace")
    session.add(WorkspaceMember(workspace_id=ctx.workspace_id, user_id=user_id, role=body.role))
    await record(
        session,
        "member.add",
        actor_id=actor_id,
        workspace_id=ctx.workspace_id,
        object_id=user_id,
        role=body.role,
    )
    await session.commit()
    return MemberResponse(user_id=user_id, email=body.email, email_verified=True, role=body.role)


async def change_member(
    session: AsyncSession, actor_id: UUID, ctx: WorkspaceContext, user_id: UUID, role: Role | None
) -> MemberResponse:
    """A missing target role removes the membership. Both paths guard the last owner."""
    member, email, verified = await repository.get_member(session, ctx, user_id)
    if Role.OWNER in (member.role, role) and ctx.role != Role.OWNER:
        raise ForbiddenError
    if (
        member.role == Role.OWNER
        and role != Role.OWNER
        and not await repository.has_other_owner(session, ctx, user_id)
    ):
        raise LastOwnerError("The workspace must keep at least one owner")
    roles: dict[str, Any] = {"previous": member.role} | ({} if role is None else {"role": role})
    # While the actor is still a member, because users can also remove themselves.
    await record(
        session,
        "member.remove" if role is None else "member.role",
        actor_id=actor_id,
        workspace_id=ctx.workspace_id,
        object_id=user_id,
        **roles,
    )
    if role is None:
        await session.delete(member)
    else:
        member.role = role
    await session.commit()
    return MemberResponse(user_id=user_id, email=email, email_verified=verified, role=member.role)
