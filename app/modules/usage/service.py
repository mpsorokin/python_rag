from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.usage.models import LLMUsage

type UsageRecorder = Callable[[LLMUsage], Awaitable[None]]


def usage_recorder(sessions: async_sessionmaker[AsyncSession]) -> UsageRecorder:
    async def record(usage: LLMUsage) -> None:
        # Keep billed calls even if a later step of the same operation fails.
        async with sessions.begin() as session:
            session.add(usage)

    return record
