"""Apply a transaction-local, unprivileged role to authenticated request work."""

from contextvars import ContextVar
from uuid import UUID

from sqlalchemy import Connection, event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

identity = ContextVar[tuple[UUID, str] | None]("request_identity", default=None)
_ROLE = "SET LOCAL ROLE knowledgehub_request"
_SCOPE = text(
    "SELECT set_config('kh.user_id', :user, true), set_config('kh.workspace_id', :space, true), "
    "set_config('kh.new_workspace', '', true)"
)


def _begin(connection: Connection) -> None:
    if scope := identity.get():
        connection.exec_driver_sql(_ROLE)
        connection.execute(_SCOPE, {"user": str(scope[0]), "space": scope[1]})


def install(engine: AsyncEngine) -> None:
    # Separate sessions for hybrid search, chat persistence and billing inherit identity.
    event.listen(engine.sync_engine, "begin", _begin)


async def set_scope(session: AsyncSession, user_id: UUID, workspace: str) -> None:
    """Name the user for SQL functions that check permissions, in this transaction only."""
    await session.execute(_SCOPE, {"user": str(user_id), "space": workspace})


async def authenticate(session: AsyncSession, user_id: UUID, workspace: str) -> None:
    # The token check already started this transaction. Future ones use the begin listener.
    await session.execute(text(_ROLE))
    await set_scope(session, user_id, workspace)
    identity.set((user_id, workspace))


async def enter_workspace(session: AsyncSession, workspace_id: UUID) -> None:
    """Open a workspace whose membership is about to be created in this transaction.

    Only pass an ID that the service generated or took from a checked invitation.
    """
    await session.execute(
        text("SELECT set_config('kh.new_workspace', :id, true)"), {"id": str(workspace_id)}
    )
