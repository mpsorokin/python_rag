"""Operator commands for accounts. They need the owner of the tables, so run them in init.

The audit log keeps every command without an actor. Addresses stay out of it.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_init_settings
from app.core.logging import request_id_var
from app.db.session import create_engine, create_session_factory
from app.modules.audit.models import AuditEvent
from app.modules.audit.service import record
from app.modules.auth.models import User
from app.modules.auth.repository import revoke_sessions
from app.modules.auth.schemas import NormalizedEmail
from app.modules.invitations.service import TTL, issue
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Role, Workspace, WorkspaceMember
from app.modules.workspaces.repository import has_other_owner


class OperatorError(Exception):
    """The command changed nothing."""


async def _find(session: AsyncSession, email: str) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        raise OperatorError("No such user")
    return user


async def invite(session: AsyncSession, email: str) -> str:
    """Print the token only here. Hand it over through a channel that proves the address."""
    invitation, token = await issue(session, email, invited_by=None)
    await record(session, "invitation.create", actor_id=None, object_id=invitation.id)
    return token


async def block(session: AsyncSession, email: str, transfer_to: str | None = None) -> None:
    user = await _find(session, email)
    memberships = select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id)
    # Changes of roles take the same locks, so no workspace loses its last active owner.
    locked = set(
        await session.scalars(
            select(Workspace.id)
            .where(Workspace.id.in_(memberships))
            .order_by(Workspace.id)
            .with_for_update()
        )
    )
    await session.refresh(user, with_for_update=True)
    if user.blocked_at:
        raise OperatorError("The user is already blocked")
    if not locked.issuperset(await session.scalars(memberships)):
        raise OperatorError("The memberships have just changed. Repeat the command")
    owned = await session.scalars(
        select(WorkspaceMember).where(
            WorkspaceMember.user_id == user.id, WorkspaceMember.role == Role.OWNER
        )
    )
    orphaned = [
        item
        for item in owned
        if not await has_other_owner(
            session, WorkspaceContext(item.workspace_id, Role.OWNER), user.id
        )
    ]
    if orphaned:
        if transfer_to is None:
            spaces = ", ".join(str(item.workspace_id) for item in orphaned)
            raise OperatorError(f"The only active owner of {spaces}. Use --transfer-to")
        heir = await _find(session, transfer_to)
        if heir.id == user.id or heir.blocked_at or not heir.email_verified:
            raise OperatorError("The new owner must be another active user with a verified address")
        for item in orphaned:
            await _transfer(session, item, heir)
    user.blocked_at = datetime.now(UTC)
    await revoke_sessions(session, user.id)
    await record(session, "user.block", actor_id=None, object_id=user.id)


async def _transfer(session: AsyncSession, owner: WorkspaceMember, heir: User) -> None:
    member = await session.get(WorkspaceMember, (owner.workspace_id, heir.id))
    previous = member.role if member else None
    if member is None:
        session.add(
            WorkspaceMember(workspace_id=owner.workspace_id, user_id=heir.id, role=Role.OWNER)
        )
    else:
        member.role = Role.OWNER
    owner.role = Role.MEMBER
    for user_id, before, after in (
        (heir.id, previous, Role.OWNER),
        (owner.user_id, Role.OWNER, Role.MEMBER),
    ):
        await record(
            session,
            "member.role",
            actor_id=None,
            workspace_id=owner.workspace_id,
            object_id=user_id,
            previous=before,
            role=after,
        )


async def unblock(session: AsyncSession, email: str) -> None:
    user = await _find(session, email)
    await session.refresh(user, with_for_update=True)
    if user.blocked_at is None:
        raise OperatorError("The user is not blocked")
    user.blocked_at = None
    # A login that was running during the block could have left a session behind.
    await revoke_sessions(session, user.id)
    await record(session, "user.unblock", actor_id=None, object_id=user.id)


async def end_sessions(session: AsyncSession, email: str | None) -> None:
    user_id = (await _find(session, email)).id if email else None
    await revoke_sessions(session, user_id)
    await record(session, "sessions.revoke", actor_id=None, object_id=user_id)


async def events(
    session: AsyncSession, request_id: str | None, workspace_id: UUID | None, limit: int
) -> list[dict[str, object]]:
    table = AuditEvent.__table__
    query = select(table).order_by(table.c.created_at.desc()).limit(limit)
    if request_id:
        query = query.where(table.c.request_id == request_id)
    if workspace_id:
        query = query.where(table.c.workspace_id == workspace_id)
    return [dict(row) for row in (await session.execute(query)).mappings()]


def _email(value: str) -> str:
    try:
        return TypeAdapter(NormalizedEmail).validate_python(value)
    except ValidationError:
        raise argparse.ArgumentTypeError("invalid email address") from None


def _parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, summary in (
        ("invite", f"print a one-time token, valid for {TTL.days} days"),
        ("block", "block a user and end their sessions"),
        ("unblock", "let a user sign in again"),
    ):
        command = commands.add_parser(name, help=summary)
        command.add_argument("email", type=_email)
        if name == "block":
            command.add_argument("--transfer-to", type=_email, metavar="EMAIL")
    revoke = commands.add_parser("revoke-sessions", help="end the sessions of one or all users")
    target = revoke.add_mutually_exclusive_group(required=True)
    target.add_argument("email", type=_email, nargs="?")
    target.add_argument("--all", action="store_true")
    audit = commands.add_parser("audit", help="print events as JSON lines, newest first")
    audit.add_argument("--request-id")
    audit.add_argument("--workspace", type=UUID)
    audit.add_argument("--limit", type=int, default=50)
    return parser.parse_args()


async def run(args: argparse.Namespace) -> None:
    engine = create_engine(get_init_settings())
    try:
        async with create_session_factory(engine).begin() as session:
            match args.command:
                case "audit":
                    for event in await events(session, args.request_id, args.workspace, args.limit):
                        print(json.dumps(event, default=str))
                    return
                case "invite":
                    token = await invite(session, args.email)
                case "block":
                    await block(session, args.email, args.transfer_to)
                case "unblock":
                    await unblock(session, args.email)
                case _:
                    await end_sessions(session, args.email)
        print(token if args.command == "invite" else f"Done, {request_id_var.get()}")
    finally:
        await engine.dispose()


def main() -> None:
    args = _parse()
    request_id_var.set(f"op_{uuid4().hex}")
    try:
        asyncio.run(run(args))
    except OperatorError as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
