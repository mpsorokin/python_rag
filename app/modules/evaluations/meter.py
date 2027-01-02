"""One question at a time per run. Reserve before every paid attempt, including retries."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from redis.asyncio import Redis
from sqlalchemy import ColumnElement, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.evaluations.models import EvaluationRun
from app.modules.usage.models import LLMUsage
from app.providers.llm.base import GenerationOptions, LLMProvider, Message, StreamEvent, TokenUsage
from app.providers.llm.factory import load_models

type Sessions = async_sessionmaker[AsyncSession]
LEASE = timedelta(minutes=5)


class BudgetExceededError(Exception):
    pass


class LostLeaseError(Exception):
    pass


class Meter:
    def __init__(self, sessions: Sessions, run: EvaluationRun, redis: Redis, limit: Decimal):
        self.sessions = sessions
        self.run = run
        self.redis = redis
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

    async def before_llm(
        self, name: str, messages: Sequence[Message], options: GenerationOptions
    ) -> None:
        if name == "fake":
            return
        # Redis SET NX serializes starts across evaluation workers. Fail closed on outage.
        while not await self.redis.set("evaluation:llm:slot", "1", nx=True, px=316):  # noqa: ASYNC110
            await asyncio.sleep(0.05)
        usage = TokenUsage(
            256 + sum(len(m.content.encode()) + 32 for m in messages),
            options.answer_tokens + options.reasoning_tokens,
        )
        await self.reserve(load_models()[name].usd_per_million.cost(usage))

    async def record(self, usage: LLMUsage) -> None:
        # Missing usage or interrupted streams retain their reservation after a crash.
        refund = self.pending if usage.input_tokens or usage.output_tokens else Decimal(0)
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
            session.add(usage)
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
        self.meter = meter

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        await self.meter.before_llm(self.name, messages, options)
        async with aclosing(self.provider.stream(messages, options)) as events:
            async for event in events:
                yield event

    async def aclose(self) -> None:
        await self.provider.aclose()
