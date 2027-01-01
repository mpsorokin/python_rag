"""Store document embeddings and usage for metered model requests."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Preserve pre-embedding chunks. Reindexing fills both fields on a new version.
    op.add_column("document_chunks", sa.Column("embedding", VECTOR(1024)))
    op.add_column("document_chunks", sa.Column("embedding_model", sa.String(128)))
    op.create_check_constraint(
        "embedding_pair", "document_chunks", "(embedding IS NULL) = (embedding_model IS NULL)"
    )
    op.execute("ALTER TABLE document_chunks ALTER embedding SET STORAGE PLAIN")
    op.create_index(
        "ix_documents_current_version_id", "documents", ["current_version_id"], unique=True
    )
    op.create_index(
        "ix_document_chunks_workspace_model", "document_chunks", ["workspace_id", "embedding_model"]
    )
    op.create_index(
        "ix_document_chunks_embedding",
        "document_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_table(
        "llm_usage",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("operation", sa.String(32), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(18, 10), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("prompt_version", sa.String(64)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_llm_usage_workspace_id", "llm_usage", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("llm_usage")
    op.drop_index("ix_documents_current_version_id", table_name="documents")
    op.drop_index("ix_document_chunks_embedding", table_name="document_chunks")
    op.drop_index("ix_document_chunks_workspace_model", table_name="document_chunks")
    op.drop_constraint("embedding_pair", "document_chunks", type_="check")
    op.drop_column("document_chunks", "embedding_model")
    op.drop_column("document_chunks", "embedding")
