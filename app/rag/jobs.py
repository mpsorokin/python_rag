"""PostgreSQL owns the retry schedule and fences writes from expired workers."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.documents.models import FINAL_STATUSES, IngestionJob, JobStatus

LEASE = timedelta(seconds=60)
MAX_ATTEMPTS = 4


class JobAbandonedError(Exception):
    """The document was deleted, the job was superseded or another attempt owns it."""


def _due() -> ColumnElement[bool]:
    # The atomic workspace model switch stages non-pending jobs without leases.
    # Such jobs may only be published together by the operator command.
    now = func.clock_timestamp()
    return and_(
        IngestionJob.status.not_in(FINAL_STATUSES),
        or_(
            and_(
                IngestionJob.status == JobStatus.PENDING,
                or_(IngestionJob.retry_at.is_(None), IngestionJob.retry_at <= now),
            ),
            IngestionJob.locked_until <= now,
        ),
    )


async def reserve_dispatches(session: AsyncSession, limit: int = 100) -> list[UUID]:
    """Throttle redispatch even if the broker accepts messages but workers are busy."""
    due = (
        select(IngestionJob.id)
        .where(_due(), IngestionJob.dispatch_after <= func.clock_timestamp())
        .order_by(IngestionJob.dispatch_after)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .cte()
    )
    jobs = await session.scalars(
        update(IngestionJob)
        .where(IngestionJob.id == due.c.id)
        .values(dispatch_after=func.clock_timestamp() + timedelta(minutes=1))
        .returning(IngestionJob.id)
    )
    return list(jobs)


async def claim(session: AsyncSession, job_id: UUID) -> IngestionJob | None:
    now = func.clock_timestamp()
    return await session.scalar(
        update(IngestionJob)
        .where(IngestionJob.id == job_id, _due())
        .values(
            attempts=IngestionJob.attempts + 1,
            status=JobStatus.EXTRACTING,
            progress=func.greatest(IngestionJob.progress, 10),
            started_at=func.coalesce(IngestionJob.started_at, now),
            locked_until=now + LEASE,
            retry_at=None,
            dispatch_after=now,
        )
        .returning(IngestionJob)
    )


def owned(job: IngestionJob) -> ColumnElement[bool]:
    return and_(
        IngestionJob.id == job.id,
        IngestionJob.status.not_in(FINAL_STATUSES),
        IngestionJob.attempts == job.attempts,
        IngestionJob.locked_until > func.clock_timestamp()
        if job.attempts
        else IngestionJob.locked_until.is_(None),
    )


async def advance(session: AsyncSession, job: IngestionJob, **values: Any) -> None:
    updated = await session.scalar(
        update(IngestionJob).where(owned(job)).values(**values).returning(IngestionJob.id)
    )
    if updated is None:
        raise JobAbandonedError


async def lock_attempt(session: AsyncSession, job: IngestionJob) -> None:
    """Keep takeover and cancellation out of the current chunk batch transaction."""
    locked = await session.scalar(select(IngestionJob.id).where(owned(job)).with_for_update())
    if locked is None:
        raise JobAbandonedError


async def defer(session: AsyncSession, job: IngestionJob, retry_after: float) -> None:
    # Old broker deliveries must also respect Retry-After.
    delay = max(retry_after, 10 * 2 ** (job.attempts - 1))
    due = func.clock_timestamp() + timedelta(seconds=delay)
    await advance(
        session, job, status=JobStatus.PENDING, locked_until=None, retry_at=due, dispatch_after=due
    )


@asynccontextmanager
async def renew_lease(
    sessions: async_sessionmaker[AsyncSession], job: IngestionJob
) -> AsyncIterator[None]:
    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(LEASE.total_seconds() / 3)
            async with sessions.begin() as session:
                await advance(session, job, locked_until=func.clock_timestamp() + LEASE)

    task = asyncio.create_task(heartbeat())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
