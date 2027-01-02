"""One question at a time per run. Reserve before every paid attempt, including retries."""

from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from sqlalchemy import ColumnElement, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.evaluations.models import EvaluationRun
from app.modules.usage.budget import add_usage
from app.modules.usage.models import LLMUsage
from app.providers.llm.base import GenerationOptions, LLMProvider, Message, StreamEvent, TokenUsage

type Sessions = async_sessionmaker[AsyncSession]
LEASE = timedelta(minutes=5)


class BudgetExceededError(Exception):
    pass


class LostLeaseError(Exception):
    pass


class Meter:
    def __init__(self, sessions: Sessions, run: EvaluationRun, limit: Decimal):
        self.sessions = sessions
        self.run = run
        self.limit = limit
        self.cost = Decimal(0)
        self.pending = Decimal(0)
        self.embedding_price = Decimal(0)

    def owned(self) -> tuple[ColumnElement[bool], ...]:
        return (
            EvaluationRun.id == self.run.id,
            EvaluationRun.attempt == self.run.attempt,
            EvaluationRun.status == "running",
        )

    async def reserve(self, amount: Decimal) -> None:
        self.pending = Decimal(0)
        if not amount:
            return
        async with self.sessions.begin() as session:
            success = await session.scalar(
                update(EvaluationRun)
                .where(
                    *self.owned(),
                    EvaluationRun.spent_usd + EvaluationRun.reserved_usd + amount <= self.limit,
                )
                .values(reserved_usd=EvaluationRun.reserved_usd + amount)
                .returning(EvaluationRun.id)
            )
            if not success:
                raise BudgetExceededError
        self.pending = amount

    async def before_embedding(self, request: httpx.Request) -> None:
        # UTF-8 bytes overestimate token count for the bundled corpus.
        await self.reserve(self.embedding_price * (len(request.content) + 256) / 1_000_000)

    async def record(self, usage: LLMUsage) -> None:
        # Calls without exact usage keep their whole reservation.
        exact = not usage.estimated and (usage.input_tokens or usage.output_tokens)
        refund = self.pending if exact else Decimal(0)
        usage.workspace_id = self.run.workspace_id
        async with self.sessions.begin() as session:
            success = await session.scalar(
                update(EvaluationRun)
                .where(*self.owned())
                .values(
                    spent_usd=EvaluationRun.spent_usd + usage.cost_usd,
                    reserved_usd=EvaluationRun.reserved_usd - refund,
                )
                .returning(EvaluationRun.id)
            )
            if not success:
                raise LostLeaseError
            await add_usage(session, usage)
        self.pending = Decimal(0)
        self.cost += usage.cost_usd

    async def renew(self, session: AsyncSession) -> None:
        success = await session.scalar(
            update(EvaluationRun)
            .where(*self.owned())
            .values(dispatch_after=datetime.now(UTC) + LEASE)
            .returning(EvaluationRun.id)
        )
        if not success:
            raise LostLeaseError


class LimitedProvider(LLMProvider):
    def __init__(self, provider: LLMProvider, meter: Meter):
        self.provider = provider
        self.name = provider.name
        self.vendor = provider.vendor
        self.meter = meter

    def cost(self, usage: TokenUsage) -> Decimal:
        return self.provider.cost(usage)

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        await self.meter.reserve(self.provider.max_cost(messages, options))
        async with aclosing(self.provider.stream(messages, options)) as events:
            async for event in events:
                yield event

    async def aclose(self) -> None:
        await self.provider.aclose()
