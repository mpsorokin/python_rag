"""Daily and monthly spending limits, enforced before a provider is called.

The platform limits from the settings are absolute. The owner of a workspace can set lower
ones and choose between a refusal and a cheaper model once they are reached.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Numeric, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.metrics import BUDGET_EVENTS
from app.modules.evaluations.models import EvaluationRun
from app.modules.usage.models import BudgetReservation, LLMUsage, WorkspaceSpend
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.modules.workspaces.models import Workspace
from app.modules.workspaces.schemas import BudgetAction, WorkspaceSettings
from app.providers.llm.errors import LLMError

logger = logging.getLogger(__name__)

WARNING_RATIO = Decimal("0.8")
# Longer than any call with its retries.
_RESERVATION_TTL = timedelta(minutes=10)

type PeriodName = Literal["day", "month"]


class BudgetExceededError(LLMError):
    """Optional search steps degrade on any LLMError, so they stop spending first."""

    status_code = HTTPStatus.PAYMENT_REQUIRED
    code = "budget_exceeded"
    public_message = "The workspace has reached its spending limit"

    def __init__(self, period: PeriodName, resets_at: datetime) -> None:
        super().__init__()
        self.details = {"period": period, "resets_at": resets_at}


@dataclass(frozen=True)
class Period:
    name: PeriodName
    spent: Decimal
    platform_limit: Decimal
    own_limit: Decimal | None
    resets_at: datetime

    @property
    def limit(self) -> Decimal:
        if self.own_limit is None:
            return self.platform_limit
        return min(self.own_limit, self.platform_limit)


@dataclass(frozen=True)
class BudgetState:
    day: Period
    month: Period
    # Running calls and the unspent budgets of unfinished evaluation runs.
    reserved: Decimal
    action: BudgetAction

    @property
    def periods(self) -> tuple[Period, Period]:
        return self.day, self.month


@dataclass(frozen=True)
class Hold:
    economy: bool


async def load_budget(session: AsyncSession, workspace_id: UUID, settings: Settings) -> BudgetState:
    now = datetime.now(UTC)
    today = now.date()
    month = today.replace(day=1)
    own_spend = WorkspaceSpend.workspace_id == workspace_id
    unspent = (
        EvaluationRun.configuration["experiment"]["budget_usd"].as_string().cast(Numeric)
        - EvaluationRun.spent_usd
    )
    row = (
        await session.execute(
            select(
                Workspace.settings,
                select(func.coalesce(func.sum(WorkspaceSpend.cost_usd), 0))
                .where(own_spend, WorkspaceSpend.day == today)
                .scalar_subquery(),
                select(func.coalesce(func.sum(WorkspaceSpend.cost_usd), 0))
                .where(own_spend, WorkspaceSpend.day >= month)
                .scalar_subquery(),
                select(func.coalesce(func.sum(BudgetReservation.amount_usd), 0))
                .where(
                    BudgetReservation.workspace_id == workspace_id,
                    BudgetReservation.expires_at > now,
                )
                .scalar_subquery(),
                select(func.coalesce(func.sum(func.greatest(unspent, 0)), 0))
                .where(
                    EvaluationRun.workspace_id == workspace_id,
                    EvaluationRun.status.in_(("queued", "running")),
                )
                .scalar_subquery(),
            ).where(Workspace.id == workspace_id)
        )
    ).one_or_none()
    if row is None:
        raise WorkspaceNotFoundError
    raw, spent_today, spent_month, reserved, evaluations = row
    own = WorkspaceSettings.model_validate(raw)
    return BudgetState(
        Period(
            "day",
            spent_today,
            settings.daily_budget_usd,
            _decimal(own.daily_budget_usd),
            _midnight(today + timedelta(days=1)),
        ),
        Period(
            "month",
            spent_month,
            settings.monthly_budget_usd,
            _decimal(own.monthly_budget_usd),
            _midnight((month + timedelta(days=32)).replace(day=1)),
        ),
        reserved + evaluations,
        own.budget_action,
    )


def _decimal(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


class Budget:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self._sessions = sessions
        self._settings = settings

    @asynccontextmanager
    async def hold(
        self, workspace_id: UUID, amount: Decimal, economy_amount: Decimal | None = None
    ) -> AsyncIterator[Hold]:
        """Reserve the highest possible cost of a call. Record its usage before leaving."""
        if not amount:
            yield Hold(economy=False)
            return
        reservation, economy = await self._reserve(workspace_id, amount, economy_amount)
        try:
            yield Hold(economy)
        finally:
            await asyncio.shield(self._release(reservation))

    async def _reserve(
        self, workspace_id: UUID, amount: Decimal, economy_amount: Decimal | None
    ) -> tuple[UUID, bool]:
        async with self._sessions.begin() as session:
            await lock_budget(session, workspace_id)
            state = await load_budget(session, workspace_id, self._settings)
            economy = False
            if exceeded := _exceeded(state, amount, own=True):
                if (
                    state.action != "cheaper_model"
                    or economy_amount is None
                    or _exceeded(state, economy_amount, own=False)
                ):
                    raise _refusal(workspace_id, exceeded)
                economy, amount = True, economy_amount
                BUDGET_EVENTS.labels("cheaper_model").inc()
            now = datetime.now(UTC)
            await session.execute(
                delete(BudgetReservation).where(
                    BudgetReservation.workspace_id == workspace_id,
                    BudgetReservation.expires_at <= now,
                )
            )
            reservation = uuid4()
            session.add(
                BudgetReservation(
                    id=reservation,
                    workspace_id=workspace_id,
                    amount_usd=amount,
                    expires_at=now + _RESERVATION_TTL,
                )
            )
        return reservation, economy

    async def _release(self, reservation: UUID) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                delete(BudgetReservation).where(BudgetReservation.id == reservation)
            )


async def lock_budget(session: AsyncSession, workspace_id: UUID) -> None:
    """Serialize checks of one workspace until the end of the transaction."""
    key = func.hashtextextended(f"budget:{workspace_id}", 0)
    await session.execute(select(func.pg_advisory_xact_lock(key)))


async def check_evaluation_budget(
    session: AsyncSession, workspace_id: UUID, amount: Decimal, settings: Settings
) -> None:
    """A run has its own limit, and the unspent part counts as reserved until it ends."""
    await lock_budget(session, workspace_id)
    state = await load_budget(session, workspace_id, settings)
    if exceeded := _exceeded(state, amount, own=True):
        raise _refusal(workspace_id, exceeded)


def _exceeded(state: BudgetState, amount: Decimal, *, own: bool) -> Period | None:
    for period in state.periods:
        limit = period.limit if own else period.platform_limit
        if period.spent + state.reserved + amount > limit:
            return period
    return None


def _refusal(workspace_id: UUID, period: Period) -> BudgetExceededError:
    BUDGET_EVENTS.labels("rejected").inc()
    logger.warning("budget_exceeded", extra={"workspace_id": workspace_id, "period": period.name})
    return BudgetExceededError(period.name, period.resets_at)


async def add_usage(session: AsyncSession, usage: LLMUsage) -> None:
    """Every recorded call must go through here to count against the limits."""
    session.add(usage)
    if not usage.cost_usd:
        return
    statement = insert(WorkspaceSpend).values(
        workspace_id=usage.workspace_id, day=datetime.now(UTC).date(), cost_usd=usage.cost_usd
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[WorkspaceSpend.workspace_id, WorkspaceSpend.day],
            set_={"cost_usd": WorkspaceSpend.cost_usd + statement.excluded.cost_usd},
        )
    )


def crossed_warning(state: BudgetState, cost: Decimal) -> list[Period]:
    """Periods in which this call passed the warning mark."""
    return [
        period
        for period in state.periods
        if period.spent - cost < WARNING_RATIO * period.limit <= period.spent
    ]
