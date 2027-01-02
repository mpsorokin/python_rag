from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAt, PrimaryKey


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        Index("ix_conversations_owner", "workspace_id", "user_id", "created_at"),
    )

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[CreatedAt]
    summary: Mapped[str | None]
    summary_message_id: Mapped[UUID | None]
    summary_revision: Mapped[int] = mapped_column(server_default="0")


class ChatMessage(Base):
    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("conversation_id", "position", "variant"),
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        CheckConstraint(
            "status IN ('sent', 'generating', 'answered', 'incomplete', "
            "'insufficient_context', 'failed', 'cancelled')",
            name="status",
        ),
    )

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID]
    conversation_id: Mapped[UUID]
    # Regeneration reuses the position immediately after the original question.
    position: Mapped[int]
    variant: Mapped[int] = mapped_column(default=1)
    role: Mapped[str]
    content: Mapped[str]
    reviewed_content: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str]
    filters: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    usage: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]
    sources: Mapped[list["MessageSource"]] = relationship(
        order_by="MessageSource.source_id", lazy="raise", passive_deletes=True
    )
    feedback: Mapped["Feedback | None"] = relationship(lazy="raise", passive_deletes=True)


class MessageSource(Base):
    __tablename__ = "message_sources"

    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[int] = mapped_column(primary_key=True)
    # Deleting a document also deletes chunks. Both SET NULL actions must finish first.
    document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL", deferrable=True, initially="DEFERRED"),
        index=True,
    )
    chunk_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "document_chunks.id", ondelete="SET NULL", deferrable=True, initially="DEFERRED"
        ),
        index=True,
    )
    filename: Mapped[str]
    section: Mapped[str | None]
    page: Mapped[int | None]
    excerpt: Mapped[str]


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (CheckConstraint("rating IN (-1, 1)", name="rating"),)

    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    rating: Mapped[int]
    comment: Mapped[str | None]
    created_at: Mapped[CreatedAt]
