from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal, Self

from fastapi import Query
from pydantic import BaseModel, Field, model_validator

from app.modules.usage.budget import WARNING_RATIO, Period
from app.modules.workspaces.schemas import BudgetAction

MAX_DAYS = 92


class DateRange(BaseModel):
    """Inclusive UTC dates. The last 30 days by default."""

    date_from: date | None = Field(default=None, alias="from")
    date_to: date | None = Field(default=None, alias="to")

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if not 0 <= (self.end - self.start).days < MAX_DAYS:
            raise ValueError(f"Expected from <= to and at most {MAX_DAYS} days")
        return self

    @property
    def end(self) -> date:
        return self.date_to or datetime.now(UTC).date()

    @property
    def start(self) -> date:
        return self.date_from or self.end - timedelta(days=29)

    @property
    def bounds(self) -> tuple[datetime, datetime]:
        """The first moment of the period and the first one after it."""
        since = datetime.combine(self.start, time(), UTC)
        return since, since + timedelta(days=(self.end - self.start).days + 1)


DateParams = Annotated[DateRange, Query()]


class PeriodBudget(BaseModel):
    limit_usd: Decimal
    spent_usd: Decimal
    status: Literal["ok", "warning", "exceeded"] = Field(
        description="warning: израсходовано не меньше 80% лимита"
    )
    resets_at: datetime

    @classmethod
    def from_period(cls, period: Period) -> Self:
        status: Literal["ok", "warning", "exceeded"] = "ok"
        if period.spent >= period.limit:
            status = "exceeded"
        elif period.spent >= WARNING_RATIO * period.limit:
            status = "warning"
        return cls(
            limit_usd=period.limit,
            spent_usd=period.spent,
            status=status,
            resets_at=period.resets_at,
        )


class BudgetResponse(BaseModel):
    day: PeriodBudget
    month: PeriodBudget
    reserved_usd: Decimal = Field(
        description="Верхняя оценка текущих вызовов и остатки бюджетов незавершённых evaluation"
    )
    action: BudgetAction = Field(
        description="Что произойдёт после лимита пространства. reject, если модель не настроена"
    )


class UsageTotals(BaseModel):
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


class UsageItem(UsageTotals):
    day: date
    model: str
    operation: str
    estimated_calls: int = Field(description="Прерванные вызовы с оценкой вместо точных токенов")


class UsageResponse(BaseModel):
    date_from: date
    date_to: date
    budget: BudgetResponse
    total: UsageTotals
    items: list[UsageItem]


class OperationStats(BaseModel):
    day: date
    model: str
    operation: str
    calls: int
    latency_p50_ms: float
    latency_p95_ms: float
    mean_cost_usd: Decimal


class ChatStats(BaseModel):
    day: date
    replies: dict[str, int] = Field(description="Ответы в чатах по статусам")


class FeedbackStats(BaseModel):
    positive: int
    negative: int


class StorageStats(BaseModel):
    documents: int
    max_documents: int
    size_bytes: int
    max_size_bytes: int


class AnalyticsResponse(BaseModel):
    date_from: date
    date_to: date
    operations: list[OperationStats]
    chats: list[ChatStats]
    feedback: FeedbackStats
    storage: StorageStats
