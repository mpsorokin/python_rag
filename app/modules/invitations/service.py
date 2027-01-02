"""Issue and accept one-time tokens that are bound to an email address."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.exceptions import AppError
from app.db import rls
from app.modules.audit.service import record
from app.modules.auth.models import User
from app.modules.invitations.models import Invitation
from app.modules.workspaces.errors import AlreadyMemberError, ForbiddenError
from app.modules.workspaces.models import Role, Workspace, WorkspaceMember
from app.providers.mail import Mailer

if TYPE_CHECKING:
    # The dependencies import the auth module, which accepts invitations.
    from app.modules.workspaces.dependencies import WorkspaceContext

TTL = timedelta(hours=72)


class InvalidInvitationError(AppError):
    """One answer for a wrong, used, expired or foreign token."""

    status_code = HTTPStatus.BAD_REQUEST
    code = "invalid_invitation"

    def __init__(self) -> None:
        super().__init__("The invitation is invalid, expired or already used")


class InvitationNotFoundError(AppError):
    status_code = HTTPStatus.NOT_FOUND
    code = "invitation_not_found"


async def issue(
    session: AsyncSession,
    email: str,
    *,
    invited_by: UUID | None,
    workspace_id: UUID | None = None,
    role: Role | None = None,
) -> tuple[Invitation, str]:
    """Replace the previous unused token. The caller commits and delivers the new one."""
    previous = [
        Invitation.email == email,
        Invitation.accepted_at.is_(None),
        Invitation.workspace_id.is_not_distinct_from(workspace_id),
    ]
    if workspace_id is None:
        # An unverified account must not cancel the operator's invitation to this address.
        previous.append(Invitation.invited_by.is_not_distinct_from(invited_by))
    await session.execute(delete(Invitation).where(*previous))
    token = security.new_token()
    invitation = Invitation(
        id=uuid4(),
        token_hash=security.token_digest(token),
        email=email,
        workspace_id=workspace_id,
        role=role,
        invited_by=invited_by,
        expires_at=datetime.now(UTC) + TTL,
    )
    session.add(invitation)
    await session.flush()
    return invitation, token


async def deliver(mailer: Mailer, email: str, token: str) -> None:
    """Send it after the commit, so that a slow mail server holds no locks."""
    await mailer.send(
        email,
        "KnowledgeHub invitation",
        "Use this one-time token to confirm your address. It expires in "
        f"{TTL // timedelta(hours=1)} hours.\n\n{token}\n\n"
        'New users send it as "invitation" when they register. Existing users sign in and '
        "accept it. If you did not expect this message, ignore it.\n",
    )


async def invite(
    session: AsyncSession, actor_id: UUID, ctx: "WorkspaceContext", email: str, role: Role
) -> tuple[Invitation, str]:
    """The role of the sender is checked here and again when the invitation is accepted."""
    if not ctx.role.can_grant(role):
        raise ForbiddenError
    member = (
        select(WorkspaceMember)
        .join(User)
        .where(WorkspaceMember.workspace_id == ctx.workspace_id, User.email == email)
    )
    if await session.scalar(select(member.exists())):
        raise AlreadyMemberError("The user is already a member of the workspace")
    invitation, token = await issue(
        session, email, invited_by=actor_id, workspace_id=ctx.workspace_id, role=role
    )
    await record(
        session,
        "invitation.create",
        actor_id=actor_id,
        workspace_id=ctx.workspace_id,
        object_id=invitation.id,
        role=role,
    )
    await session.commit()
    return invitation, token


async def revoke(
    session: AsyncSession, actor_id: UUID, ctx: "WorkspaceContext", invitation_id: UUID
) -> None:
    revoked = await session.scalar(
        delete(Invitation)
        .where(
            Invitation.id == invitation_id,
            Invitation.workspace_id == ctx.workspace_id,
            Invitation.accepted_at.is_(None),
        )
        .returning(Invitation.id)
    )
    if revoked is None:
        raise InvitationNotFoundError("Invitation not found")
    await record(
        session,
        "invitation.revoke",
        actor_id=actor_id,
        workspace_id=ctx.workspace_id,
        object_id=invitation_id,
    )
    await session.commit()


def _usable(token: str, email: str) -> tuple[ColumnElement[bool], ...]:
    return (
        Invitation.token_hash == security.token_digest(token),
        Invitation.email == email,
        Invitation.accepted_at.is_(None),
        Invitation.expires_at > datetime.now(UTC),
    )


async def find(session: AsyncSession, token: str, email: str) -> Invitation:
    invitation = await session.scalar(select(Invitation).where(*_usable(token, email)))
    if invitation is None:
        raise InvalidInvitationError
    return invitation


async def accept(session: AsyncSession, user: User, token: str, *, row_policies: bool) -> None:
    """Verify the address and grant the role in one transaction. Call it in the login role."""
    invitation = await find(session, token, user.email)
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)
        await session.flush()
    workspace_id, role = invitation.workspace_id, invitation.role
    if workspace_id is not None:
        # From here on the user's row policies apply, except for this one workspace.
        if row_policies:
            await rls.authenticate(session, user.id, "")
        else:
            await rls.set_scope(session, user.id, "")
        await rls.enter_workspace(session, workspace_id)
        # The same lock as for role changes, taken before the row of the invitation.
        await session.execute(
            select(Workspace.id).where(Workspace.id == workspace_id).with_for_update()
        )
    # Of two parallel requests the second one waits here and then finds nothing.
    claimed = await session.scalar(
        update(Invitation)
        .where(*_usable(token, user.email))
        .values(accepted_at=datetime.now(UTC))
        .returning(Invitation.id)
        .execution_options(synchronize_session=False)
    )
    if claimed is None:
        raise InvalidInvitationError
    if workspace_id is not None and role is not None:
        inviter = await session.scalar(
            select(WorkspaceMember.role)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == invitation.invited_by,
                User.blocked_at.is_(None),
            )
        )
        if inviter is None or not inviter.can_grant(role):
            raise InvalidInvitationError
        joined = await session.scalar(
            insert(WorkspaceMember)
            .values(workspace_id=workspace_id, user_id=user.id, role=role)
            .on_conflict_do_nothing()
            .returning(WorkspaceMember.user_id)
        )
        if joined:
            await record(
                session,
                "member.join",
                actor_id=user.id,
                workspace_id=workspace_id,
                object_id=user.id,
                role=role,
                invited_by=str(invitation.invited_by),
            )
    await session.commit()
