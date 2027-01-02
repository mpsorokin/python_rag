"""Keep a private review alongside the model answer."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    op.add_column("messages", sa.Column("reviewed_content", sa.Text()))
    op.add_column("messages", sa.Column("reviewed_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("messages", "reviewed_at")
    op.drop_column("messages", "reviewed_content")
