"""Spending limits of workspaces."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.add_column(
        "llm_usage", sa.Column("estimated", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.create_index("ix_llm_usage_workspace_created", "llm_usage", ["workspace_id", "created_at"])
    op.drop_index("ix_llm_usage_workspace_id", table_name="llm_usage")
    op.create_table(
        "workspace_spend",
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("cost_usd", sa.Numeric(18, 10), nullable=False),
    )
    op.execute(
        "INSERT INTO workspace_spend (workspace_id, day, cost_usd) "
        "SELECT workspace_id, (created_at AT TIME ZONE 'UTC')::date, sum(cost_usd) "
        "FROM llm_usage GROUP BY 1, 2"
    )
    op.create_table(
        "budget_reservations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("amount_usd", sa.Numeric(18, 10), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("budget_reservations")
    op.drop_table("workspace_spend")
    op.create_index("ix_llm_usage_workspace_id", "llm_usage", ["workspace_id"])
    op.drop_index("ix_llm_usage_workspace_created", table_name="llm_usage")
    op.drop_column("llm_usage", "estimated")
