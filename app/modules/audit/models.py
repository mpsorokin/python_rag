from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAt, PrimaryKey


class AuditEvent(Base):
    """No foreign keys: an event outlives the workspace, the user and the object it names."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("result IN ('success', 'denied')", name="result"),
        Index("ix_audit_events_workspace_created", "workspace_id", "created_at"),
    )

    id: Mapped[PrimaryKey]
    created_at: Mapped[CreatedAt]
    # Empty for operator commands.
    actor_id: Mapped[UUID | None]
    workspace_id: Mapped[UUID | None]
    action: Mapped[str] = mapped_column(String(64))
    object_id: Mapped[UUID | None]
    result: Mapped[str] = mapped_column(String(16))
    request_id: Mapped[str | None] = mapped_column(String(64), index=True)
    # Roles, setting names and their values. Never addresses, tokens or document text.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
