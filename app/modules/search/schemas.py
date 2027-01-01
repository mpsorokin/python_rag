import json
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, field_validator

from app.modules.workspaces.schemas import TopK


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    filename: str | None = Field(default=None, max_length=255, pattern=r"^[^\x00]+$")
    section_title: str | None = Field(default=None, max_length=2048, pattern=r"^[^\x00]+$")
    page_number: int | None = Field(default=None, ge=1, le=2**31 - 1)
    metadata: dict[str, JsonValue] = Field(default_factory=dict, max_length=32)

    @field_validator("metadata")
    @classmethod
    def check_jsonb(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        # PostgreSQL JSONB cannot represent NUL characters or non-finite numbers.
        if r"\u0000" in json.dumps(value, allow_nan=False).replace("\\\\", ""):
            raise ValueError("Invalid metadata filter")
        return value


Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32_768)]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Query
    top_k: TopK | None = Field(default=None, strict=True)
    filters: SearchFilters = Field(default_factory=SearchFilters)


class SearchHit(BaseModel):
    chunk_id: UUID
    document_id: UUID
    filename: str
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_title: str | None
    metadata: dict[str, Any]
    score: float = Field(description="Cosine similarity")
    rank: int


class SearchResponse(BaseModel):
    items: list[SearchHit]


class StageTimings(BaseModel):
    embedding: float
    retrieval: float
    total: float


class RetrievalResponse(SearchResponse):
    embedding_model: str
    top_k: int
    exact_fallback: bool
    timings_ms: StageTimings


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    INSUFFICIENT_CONTEXT = "insufficient_context"
    INCOMPLETE = "incomplete"


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Query
    filters: SearchFilters = Field(default_factory=SearchFilters)


class AnswerSource(BaseModel):
    source_id: int = Field(description="Номер ссылки [n] в тексте ответа")
    document_id: UUID
    filename: str
    section: str | None
    page: int | None
    chunk_id: UUID
    excerpt: str


class AnswerUsage(BaseModel):
    input_tokens: int = Field(description="Включая токены из кеша провайдера")
    output_tokens: int = Field(description="Включая рассуждение модели")


class AskResponse(BaseModel):
    answer: str
    status: AnswerStatus = Field(description="incomplete: ответ обрезан по лимиту токенов")
    sources: list[AnswerSource] = Field(description="Только источники, на которые ссылается ответ")
    usage: AnswerUsage
    latency_ms: int
