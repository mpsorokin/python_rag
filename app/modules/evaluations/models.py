from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Numeric
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAt, PrimaryKey


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONB)
    commit: Mapped[str]
    dataset_version: Mapped[str]
    status: Mapped[str] = mapped_column(default="queued")
    error: Mapped[str | None]
    attempt: Mapped[int] = mapped_column(default=0)
    dispatch_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    spent_usd: Mapped[Decimal] = mapped_column(Numeric(18, 10), default=Decimal(0))
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(18, 10), default=Decimal(0))
    created_at: Mapped[CreatedAt]


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("evaluation_runs.id", ondelete="CASCADE"), primary_key=True
    )
    variant: Mapped[str] = mapped_column(primary_key=True)
    repetition: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[str] = mapped_column(primary_key=True)
    category: Mapped[str]
    metrics: Mapped[dict[str, float | None]] = mapped_column(JSONB)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]
