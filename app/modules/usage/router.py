"""Spending and activity of a workspace. Private chats appear only as counts."""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import ColumnElement, Date, cast, func, select
from sqlalchemy.orm import InstrumentedAttribute

from app.api.docs import errors
from app.core.config import Settings
from app.db.session import Session
from app.modules.conversations.models import ChatMessage, Feedback
from app.modules.documents.repository import stored_files
from app.modules.usage.budget import load_budget
from app.modules.usage.models import LLMUsage
from app.modules.usage.schemas import (
    AnalyticsResponse,
    BudgetResponse,
    ChatStats,
    DateParams,
    DateRange,
    FeedbackStats,
    OperationStats,
    PeriodBudget,
    StorageStats,
    UsageItem,
    UsageResponse,
    UsageTotals,
)
from app.modules.workspaces.dependencies import AdminContext
from app.modules.workspaces.errors import WorkspaceNotFoundError

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Usage"])


def _day(column: InstrumentedAttribute[datetime]) -> ColumnElement[date]:
    return cast(func.timezone("UTC", column), Date)


def _within(
    workspace: InstrumentedAttribute[UUID],
    created: InstrumentedAttribute[datetime],
    workspace_id: UUID,
    period: DateRange,
) -> tuple[ColumnElement[bool], ...]:
    start = datetime(period.start.year, period.start.month, period.start.day, tzinfo=UTC)
    days = (period.end - period.start).days + 1
    return workspace == workspace_id, created >= start, created < start + timedelta(days=days)


@router.get(
    "/usage", summary="Токены, расходы и лимиты", responses=errors(403, WorkspaceNotFoundError)
)
async def usage(
    ctx: AdminContext, session: Session, request: Request, period: DateParams
) -> UsageResponse:
    """Возвращает расходы и бюджет для администратора. Даты UTC включительно, до 92 дней.

    Пример — `GET /api/v1/workspaces/{workspace_id}/usage?from=2027-01-01&to=2027-01-31`
    """
    settings: Settings = request.app.state.settings
    day = _day(LLMUsage.created_at)
    rows = await session.execute(
        select(
            day.label("day"),
            LLMUsage.model,
            LLMUsage.operation,
            func.count().label("calls"),
            func.sum(LLMUsage.input_tokens).label("input_tokens"),
            func.sum(LLMUsage.output_tokens).label("output_tokens"),
            func.sum(LLMUsage.cost_usd).label("cost_usd"),
            func.count().filter(LLMUsage.estimated).label("estimated_calls"),
        )
        .where(*_within(LLMUsage.workspace_id, LLMUsage.created_at, ctx.workspace_id, period))
        .group_by(day, LLMUsage.model, LLMUsage.operation)
        .order_by(day, LLMUsage.model, LLMUsage.operation)
    )
    items = [UsageItem.model_validate(dict(row)) for row in rows.mappings()]
    budget = await load_budget(session, ctx.workspace_id, settings)
    return UsageResponse(
        date_from=period.start,
        date_to=period.end,
        budget=BudgetResponse(
            day=PeriodBudget.from_period(budget.day),
            month=PeriodBudget.from_period(budget.month),
            reserved_usd=budget.reserved,
            action=budget.action if settings.llm_budget_model else "reject",
        ),
        total=UsageTotals(
            calls=sum(item.calls for item in items),
            input_tokens=sum(item.input_tokens for item in items),
            output_tokens=sum(item.output_tokens for item in items),
            cost_usd=sum((item.cost_usd for item in items), Decimal(0)),
        ),
        items=items,
    )


@router.get(
    "/analytics",
    summary="Задержки, ответы в чатах и оценки",
    responses=errors(403, WorkspaceNotFoundError),
)
async def analytics(
    ctx: AdminContext, session: Session, request: Request, period: DateParams
) -> AnalyticsResponse:
    """Возвращает агрегаты по задержкам, оценкам, чатам и файлам без текстов сообщений.

    Пример — `GET /api/v1/workspaces/{workspace_id}/analytics?from=2027-01-01&to=2027-01-31`
    """
    settings: Settings = request.app.state.settings
    day = _day(LLMUsage.created_at)
    operations = await session.execute(
        select(
            day.label("day"),
            LLMUsage.model,
            LLMUsage.operation,
            func.count().label("calls"),
            func.percentile_cont(0.5).within_group(LLMUsage.latency_ms).label("latency_p50_ms"),
            func.percentile_cont(0.95).within_group(LLMUsage.latency_ms).label("latency_p95_ms"),
            func.avg(LLMUsage.cost_usd).label("mean_cost_usd"),
        )
        .where(
            *_within(LLMUsage.workspace_id, LLMUsage.created_at, ctx.workspace_id, period),
            # An interrupted call tells nothing about the speed of the model.
            LLMUsage.estimated.is_(False),
        )
        .group_by(day, LLMUsage.model, LLMUsage.operation)
        .order_by(day, LLMUsage.model, LLMUsage.operation)
    )
    replies = _within(ChatMessage.workspace_id, ChatMessage.created_at, ctx.workspace_id, period)
    chat_day = _day(ChatMessage.created_at)
    statuses: dict[date, dict[str, int]] = defaultdict(dict)
    for when, status, count in await session.execute(
        select(chat_day, ChatMessage.status, func.count())
        .where(*replies, ChatMessage.role == "assistant")
        .group_by(chat_day, ChatMessage.status)
        .order_by(chat_day, ChatMessage.status)
    ):
        statuses[when][status] = count
    votes = (
        await session.execute(
            select(
                func.count().filter(Feedback.rating == 1),
                func.count().filter(Feedback.rating == -1),
            )
            .join(ChatMessage, ChatMessage.id == Feedback.message_id)
            .where(*replies)
        )
    ).one()
    documents, size = await stored_files(session, ctx)
    return AnalyticsResponse(
        date_from=period.start,
        date_to=period.end,
        operations=[OperationStats.model_validate(dict(row)) for row in operations.mappings()],
        chats=[ChatStats(day=when, replies=counts) for when, counts in statuses.items()],
        feedback=FeedbackStats(positive=votes[0], negative=votes[1]),
        storage=StorageStats(
            documents=documents,
            max_documents=settings.max_documents,
            size_bytes=size,
            max_size_bytes=settings.max_storage_mb * 2**20,
        ),
    )
