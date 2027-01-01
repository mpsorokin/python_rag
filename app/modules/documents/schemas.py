from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.documents.models import JobStatus
from app.rag.loaders.base import DocumentFormat


class DocumentResponse(BaseModel):
    id: UUID
    workspace_id: UUID
    filename: str
    format: DocumentFormat
    size_bytes: int
    sha256: str
    uploaded_by: UUID | None
    created_at: datetime
    status: JobStatus = Field(description="Статус последней индексации")
    searchable: bool = Field(description="Есть готовая версия, доступная поиску")


class JobError(BaseModel):
    code: str
    message: str


class DocumentStatusResponse(BaseModel):
    document_id: UUID
    job_id: UUID
    version: int
    status: JobStatus
    progress: int = Field(ge=0, le=100)
    searchable: bool
    error: JobError | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ChunkResponse(BaseModel):
    id: UUID
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_title: str | None
    metadata: dict[str, Any]
