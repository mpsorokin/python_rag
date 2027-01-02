from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAt, PrimaryKey, text_enum
from app.rag.chunking.base import ChunkStrategy
from app.rag.loaders.base import DocumentFormat


class JobStatus(StrEnum):
    PENDING = "pending"
    EXTRACTING = "extracting"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    PUBLISHING = "publishing"
    READY = "ready"
    FAILED = "failed"


FINAL_STATUSES = (JobStatus.READY, JobStatus.FAILED)


class Document(Base):
    """Only chunks of `current_version_id` are visible to search."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "sha256"),
        ForeignKeyConstraint(
            ["workspace_id", "id", "current_version_id"],
            [
                "document_versions.workspace_id",
                "document_versions.document_id",
                "document_versions.id",
            ],
            name="fk_documents_current_version",
            use_alter=True,
        ),
    )

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    format: Mapped[DocumentFormat] = mapped_column(text_enum(DocumentFormat, "format"))
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    current_version_id: Mapped[UUID | None] = mapped_column(index=True, unique=True)
    created_at: Mapped[CreatedAt]


class DocumentVersion(Base):
    """One indexing of the source file with a snapshot of its chunking settings."""

    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "document_id", "id"),
        UniqueConstraint("document_id", "number"),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name="fk_document_versions_document",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID]
    document_id: Mapped[UUID]
    number: Mapped[int]
    # Reindexing reads the same file, so several versions can share a key.
    storage_key: Mapped[str] = mapped_column(String(255))
    chunk_strategy: Mapped[ChunkStrategy] = mapped_column(
        text_enum(ChunkStrategy, "chunk_strategy")
    )
    chunk_size: Mapped[int]
    chunk_overlap: Mapped[int]
    created_at: Mapped[CreatedAt]


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_version_id", "chunk_index"),
        ForeignKeyConstraint(
            ["workspace_id", "document_id", "document_version_id"],
            [
                "document_versions.workspace_id",
                "document_versions.document_id",
                "document_versions.id",
            ],
            name="fk_document_chunks_version",
            ondelete="CASCADE",
        ),
        Index("ix_document_chunks_document_id", "document_id"),
        Index("ix_document_chunks_workspace_model", "workspace_id", "embedding_model"),
        Index(
            "ix_document_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunks_search_vector", "search_vector", postgresql_using="gin"),
        CheckConstraint("(embedding IS NULL) = (embedding_model IS NULL)", name="embedding_pair"),
    )

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID]
    document_id: Mapped[UUID]
    document_version_id: Mapped[UUID]
    chunk_index: Mapped[int]
    content: Mapped[str]
    token_count: Mapped[int]
    # Rows published before migration 0003 remain readable until reindexed.
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR(1024), deferred=True)
    embedding_model: Mapped[str | None] = mapped_column(String(128))
    # "russian" also stems English words. "simple" keeps every word as written.
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('russian'::regconfig, content)"
            " || to_tsvector('simple'::regconfig, content)",
            persisted=True,
        ),
        deferred=True,
    )
    page_number: Mapped[int | None]
    section_title: Mapped[str | None]
    # "metadata" is reserved by the declarative base.
    extra: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[CreatedAt]


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        UniqueConstraint("document_version_id"),
        ForeignKeyConstraint(
            ["workspace_id", "document_id", "document_version_id"],
            [
                "document_versions.workspace_id",
                "document_versions.document_id",
                "document_versions.id",
            ],
            name="fk_ingestion_jobs_version",
            ondelete="CASCADE",
        ),
        # A new job must supersede the unfinished one.
        Index(
            "uq_ingestion_jobs_active_document",
            "document_id",
            unique=True,
            postgresql_where=text("status NOT IN ('ready', 'failed')"),
        ),
        Index(
            "ix_ingestion_jobs_dispatch",
            "dispatch_after",
            postgresql_where=text("status NOT IN ('ready', 'failed')"),
        ),
    )

    id: Mapped[PrimaryKey]
    workspace_id: Mapped[UUID]
    document_id: Mapped[UUID]
    document_version_id: Mapped[UUID]
    status: Mapped[JobStatus] = mapped_column(
        text_enum(JobStatus, "status"), default=JobStatus.PENDING
    )
    progress: Mapped[int] = mapped_column(SmallInteger, default=0)
    # Each claim increments the attempt number. Older owners can no longer write.
    attempts: Mapped[int] = mapped_column(server_default="0")
    chunk_count: Mapped[int | None]
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dispatch_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now() + interval '1 minute'")
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None]
    created_at: Mapped[CreatedAt]
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
