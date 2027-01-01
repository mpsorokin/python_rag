"""Lease ingestion jobs and version cached workspace settings."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspaces",
        sa.Column("settings_version", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "ingestion_jobs", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("ingestion_jobs", sa.Column("chunk_count", sa.Integer()))
    for column in ("locked_until", "retry_at"):
        op.add_column("ingestion_jobs", sa.Column(column, sa.DateTime(timezone=True)))
    op.add_column(
        "ingestion_jobs",
        sa.Column(
            "dispatch_after",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now() + interval '1 minute'"),
        ),
    )
    # The old in-process runner cannot resume after deployment.
    op.execute(
        "UPDATE ingestion_jobs SET status = 'pending', dispatch_after = now() "
        "WHERE status NOT IN ('ready', 'failed')"
    )
    op.create_index(
        "ix_ingestion_jobs_dispatch",
        "ingestion_jobs",
        ["dispatch_after"],
        postgresql_where=sa.text("status NOT IN ('ready', 'failed')"),
    )


def downgrade() -> None:
    op.drop_index("ix_ingestion_jobs_dispatch", table_name="ingestion_jobs")
    for column in ("dispatch_after", "retry_at", "locked_until", "chunk_count", "attempts"):
        op.drop_column("ingestion_jobs", column)
    op.drop_column("workspaces", "settings_version")
