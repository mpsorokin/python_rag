"""Apply a transaction-local, unprivileged role to authenticated request work."""

from contextvars import ContextVar
from uuid import UUID

from sqlalchemy import Connection, event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

identity = ContextVar[tuple[UUID, str] | None]("request_identity", default=None)
_SCOPE = text(
    "SELECT set_config('kh.user_id', :user, true), set_config('kh.workspace_id', :space, true)"
)


def _begin(connection: Connection) -> None:
    if scope := identity.get():
        connection.exec_driver_sql("SET LOCAL ROLE knowledgehub_request")
        connection.execute(_SCOPE, {"user": str(scope[0]), "space": scope[1]})


def install(engine: AsyncEngine) -> None:
    # Separate sessions for hybrid search, chat persistence and billing inherit identity.
    event.listen(engine.sync_engine, "begin", _begin)


async def authenticate(session: AsyncSession, user_id: UUID, workspace: str) -> None:
    # The token check already started this transaction. Future ones use the begin listener.
    await session.execute(text("SET LOCAL ROLE knowledgehub_request"))
    await session.execute(_SCOPE, {"user": str(user_id), "space": workspace})
    identity.set((user_id, workspace))
