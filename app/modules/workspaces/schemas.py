from datetime import datetime
from typing import Annotated, Literal, Self, TypedDict
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
    with_config,
)

from app.modules.auth.schemas import NormalizedEmail
from app.modules.workspaces.models import Role, Workspace
from app.providers.recipients import Recipient
from app.rag.chunking.base import ChunkStrategy

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ChunkSize = Annotated[int, Field(ge=1, le=8192)]
ChunkOverlap = Annotated[int, Field(ge=0, le=8191)]
# Strict models accept only enum members. Allow plain strings from JSON and the database.
Strategy = Annotated[ChunkStrategy, Field(strict=False)]
TopK = Annotated[int, Field(ge=1, le=100)]
Temperature = Annotated[float, Field(ge=0, le=2)]
SearchMode = Literal["vector", "keyword", "hybrid"]
Usd = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]
BudgetAction = Literal["reject", "cheaper_model"]


class WorkspaceSettings(BaseModel):
    # Stored settings can hold fields of a newer release after a rollback. Ignore them.
    model_config = ConfigDict(extra="ignore", strict=True)

    chunk_strategy: Strategy = ChunkStrategy.STRUCTURE
    chunk_size: ChunkSize = 512
    chunk_overlap: ChunkOverlap = 64
    retrieval_top_k: TopK = 20
    context_top_k: TopK = 5
    temperature: Temperature = Field(
        default=0.1,
        description="Применяется, только если модель ответов её поддерживает. "
        "У моделей MiniMax температура зафиксирована",
    )
    search_mode: SearchMode = "hybrid"
    reranking_enabled: bool = True
    query_rewriting_enabled: bool = False
    multi_query_enabled: bool = False
    semantic_cache_enabled: bool = False
    adaptive_retrieval: bool = False
    agentic_retrieval: bool = False
    graph_retrieval: bool = False
    citations_required: bool = True
    daily_budget_usd: Usd | None = Field(
        default=None, description="Лимит за сутки UTC. Не может превысить лимит платформы"
    )
    monthly_budget_usd: Usd | None = Field(default=None, description="Лимит за месяц UTC")
    budget_action: BudgetAction = Field(
        default="reject",
        description="После лимита пространства: отказ или ответы модели LLM_BUDGET_MODEL. "
        "После лимита платформы всегда отказ",
    )

    @model_validator(mode="after")
    def check_limits(self) -> Self:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        if self.context_top_k > self.retrieval_top_k:
            raise ValueError("context_top_k cannot exceed retrieval_top_k")
        return self


class NewSettings(WorkspaceSettings):
    model_config = ConfigDict(extra="forbid")


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    settings: NewSettings = Field(default_factory=NewSettings)
    data_recipients: list[Recipient] | None = Field(
        default=None,
        description="Компании, которым можно отправлять текст пространства. По умолчанию "
        "поставщики текущих моделей без запасных",
    )


@with_config(ConfigDict(extra="forbid", strict=True))
class SettingsPatch(TypedDict, total=False):
    chunk_strategy: Strategy
    chunk_size: ChunkSize
    chunk_overlap: ChunkOverlap
    retrieval_top_k: TopK
    context_top_k: TopK
    temperature: Temperature
    search_mode: SearchMode
    reranking_enabled: bool
    query_rewriting_enabled: bool
    multi_query_enabled: bool
    semantic_cache_enabled: bool
    adaptive_retrieval: bool
    agentic_retrieval: bool
    graph_retrieval: bool
    citations_required: bool
    daily_budget_usd: Usd | None
    monthly_budget_usd: Usd | None
    budget_action: BudgetAction


@with_config(ConfigDict(extra="forbid"))
class WorkspacePatch(TypedDict, total=False):
    name: Name
    settings: SettingsPatch
    data_recipients: list[Recipient]


class WorkspaceResponse(BaseModel):
    id: UUID
    name: str
    settings: WorkspaceSettings
    data_recipients: list[str]
    embedding_model: str
    index_version: int
    created_at: datetime
    role: Role

    @classmethod
    def from_workspace(cls, workspace: Workspace, role: Role) -> Self:
        return cls(
            id=workspace.id,
            name=workspace.name,
            settings=WorkspaceSettings.model_validate(workspace.settings),
            data_recipients=workspace.data_recipients,
            embedding_model=workspace.embedding_model,
            index_version=workspace.index_version,
            created_at=workspace.created_at,
            role=role,
        )


class MemberCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: NormalizedEmail
    role: Role = Role.VIEWER


class MemberPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


class MemberResponse(BaseModel):
    user_id: UUID
    email: str
    email_verified: bool
    role: Role
