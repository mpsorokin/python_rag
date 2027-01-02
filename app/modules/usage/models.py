from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAt, PrimaryKey


class LLMUsage(Base):
    """One metered provider call. No query or document text is stored here."""

    __tablename__ = "llm_usage"
    __table_args__ = (Index("ix_llm_usage_workspace_created", "workspace_id", "created_at"),)

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    operation: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(18, 10))
    latency_ms: Mapped[int]
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    # The call was interrupted before the provider reported its tokens.
    estimated: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[CreatedAt]


class WorkspaceSpend(Base):
    """Running total per UTC day. Checking a limit must not add up every call of a month."""

    __tablename__ = "workspace_spend"

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(primary_key=True)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(18, 10))


class BudgetReservation(Base):
    """Upper bound for the cost of a running call. Expires if the process dies."""

    __tablename__ = "budget_reservations"

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(18, 10))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
