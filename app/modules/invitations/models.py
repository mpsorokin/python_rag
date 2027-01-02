from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAt, PrimaryKey, text_enum
from app.modules.workspaces.models import Role


class Invitation(Base):
    """One-time proof that the holder reads the mail of an address.

    With a workspace it also grants a role there.
    """

    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint("(workspace_id IS NULL) = (role IS NULL)", name="grant"),
        Index("ix_invitations_workspace", "workspace_id", "created_at"),
    )

    id: Mapped[PrimaryKey]
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    workspace_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    role: Mapped[Role | None] = mapped_column(text_enum(Role, "role"))
    # Empty for invitations of the operator.
    invited_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[CreatedAt]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
