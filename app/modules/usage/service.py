import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.metrics import BUDGET_EVENTS, PROVIDER_COST, PROVIDER_SECONDS, PROVIDER_TOKENS
from app.modules.usage.budget import add_usage, crossed_warning, load_budget
from app.modules.usage.models import LLMUsage

logger = logging.getLogger(__name__)

type UsageRecorder = Callable[[LLMUsage], Awaitable[None]]


def usage_recorder(
    sessions: async_sessionmaker[AsyncSession], settings: Settings | None = None
) -> UsageRecorder:
    """With settings, also warn when a workspace comes close to a spending limit."""

    async def record(usage: LLMUsage) -> None:
        _observe(usage)
        # Keep billed calls even if a later step of the same operation fails.
        async with sessions.begin() as session:
            await add_usage(session, usage)
            if settings is None or not usage.cost_usd:
                return
            state = await load_budget(session, usage.workspace_id, settings)
        for period in crossed_warning(state, usage.cost_usd):
            BUDGET_EVENTS.labels("warning").inc()
            logger.warning(
                "budget_warning",
                extra={
                    "workspace_id": usage.workspace_id,
                    "period": period.name,
                    "spent_usd": period.spent,
                    "limit_usd": period.limit,
                },
            )

    return record


def _observe(usage: LLMUsage) -> None:
    labels = (usage.operation, usage.model)
    PROVIDER_TOKENS.labels(*labels, "input").inc(usage.input_tokens)
    PROVIDER_TOKENS.labels(*labels, "output").inc(usage.output_tokens)
    PROVIDER_COST.labels(*labels).inc(float(usage.cost_usd))
    if not usage.estimated:
        PROVIDER_SECONDS.labels(*labels).observe(usage.latency_ms / 1000)
