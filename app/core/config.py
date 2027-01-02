"""Application settings from the environment and .env."""

from decimal import Decimal
from functools import lru_cache
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# "none" turns reasoning off where the model allows it.
Effort = Literal["none", "low", "medium", "high", "xhigh", "max"]
DEFAULT_LLM_MODEL = "MiniMax-M3.1-Flash"
_CREDENTIALS = {
    "jwt_secret",
    "postgres_password",
    "api_db_password",
    "worker_db_password",
    "redis_password",
    "s3_access_key",
    "s3_secret_key",
}


class TokenBudget(BaseModel):
    """Limits for one request. Reasoning is reserved on top of the answer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    system: int = Field(default=1_000, ge=1)
    history: int = Field(default=3_000, ge=0)
    documents: int = Field(default=8_000, ge=200)
    question: int = Field(default=1_000, ge=1)
    answer: int = Field(default=3_000, ge=1)
    reasoning: int = Field(default=4_000, ge=0)

    @property
    def total(self) -> int:
        return self.system + self.history + self.documents + self.question + self.answer


class RateLimits(BaseModel):
    """Incoming requests per minute. A short burst may use a whole minute's allowance at once."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ip: int = Field(default=600, ge=1)
    # Login, registration, invitations and token refresh from one address.
    auth_ip: int = Field(default=20, ge=1)
    # Login attempts for one email from any address.
    login_email: int = Field(default=20, ge=1)
    user: int = Field(default=300, ge=1)
    # Letters with one-time tokens.
    mail_user: int = Field(default=5, ge=1)
    search_user: int = Field(default=60, ge=1)
    ask_user: int = Field(default=20, ge=1)
    ask_workspace: int = Field(default=60, ge=1)


class ProcessSettings(BaseSettings):
    """Common to every process. Each one only declares, and so only receives, what it needs."""

    # Ignore variables used only by Docker Compose.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
        hide_input_in_errors=True,
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    git_commit: str = ""

    @model_validator(mode="after")
    def check_production_secrets(self) -> Self:
        if self.environment == "production":
            for name in _CREDENTIALS & type(self).model_fields.keys():
                value: str = getattr(self, name).get_secret_value()
                if not value.strip() or value.startswith("local-dev-only"):
                    raise ValueError(f"Replace the {name.upper()} value from .env.example")
        return self


class BrokerSettings(ProcessSettings):
    """All that Beat needs."""

    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_password: SecretStr
    redis_broker_db: int = Field(default=0, ge=0)
    redis_cache_db: int = Field(default=1, ge=0)

    @model_validator(mode="after")
    def separate_redis_databases(self) -> Self:
        if self.redis_broker_db == self.redis_cache_db:
            raise ValueError("Redis broker and cache require separate databases")
        return self


class StoreSettings(ProcessSettings):
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str

    s3_endpoint_url: str
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr
    s3_secret_key: SecretStr
    s3_bucket: str

    @property
    def database_url(self) -> URL:
        """SQLAlchemy masks the password in str() and repr()."""
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


class InitSettings(StoreSettings):
    """Migrations, roles and operator commands. The only process that owns the tables."""

    # Without a password the role exists but cannot log in.
    api_db_password: SecretStr = SecretStr("")
    worker_db_password: SecretStr = SecretStr("")


class Settings(BrokerSettings, StoreSettings):
    """Workers, and everything that the API shares with them."""

    embedding_provider: Literal["openai", "voyage", "fake", "local"] = "openai"
    openai_api_key: SecretStr = SecretStr("")
    voyage_api_key: SecretStr = SecretStr("")
    embedding_concurrency: int = Field(default=4, ge=1, le=32)
    embedding_batch_tokens: int = Field(default=32_000, ge=1, le=300_000)
    embedding_timeout_seconds: float = Field(default=20, gt=0)

    minimax_api_key: SecretStr = SecretStr("")
    minimax_anthropic_base_url: str = "https://api.minimax.io/anthropic"
    minimax_openai_base_url: str = "https://api.minimax.io/v1"
    openai_base_url: str = "https://api.openai.com/v1"
    # Model IDs refer to app/providers/llm/models.toml.
    llm_answer_model: str = DEFAULT_LLM_MODEL
    llm_complex_model: str = ""
    llm_answer_effort: Effort = "medium"
    llm_fallback_models: str = ""
    llm_timeout_seconds: float = Field(default=60, gt=0)
    token_budget: TokenBudget = TokenBudget()
    chat_history_messages: int = Field(default=10, ge=1, le=100)
    # Query rewriting and reranking. After the timeout the search goes on without the step.
    llm_utility_model: str = DEFAULT_LLM_MODEL
    llm_utility_effort: Effort = "medium"
    rewrite_timeout_seconds: float = Field(default=4, gt=0)
    rerank_timeout_seconds: float = Field(default=6, gt=0)

    # The limit of one MiniMax account, shared by the API and the workers.
    minimax_rpm: int = Field(default=100, ge=10)
    max_concurrent_asks: int = Field(default=20, ge=1, description="Per workspace")
    max_documents: int = Field(default=1_000, ge=1, description="Per workspace")
    max_storage_mb: int = Field(default=2_048, ge=1, description="Per workspace")
    # Ceilings for every workspace in UTC days and months. Owners can only set lower limits.
    daily_budget_usd: Decimal = Field(default=Decimal(5), ge=0)
    monthly_budget_usd: Decimal = Field(default=Decimal(50), ge=0)
    # Answers after the owner's limit if the workspace allows it. Empty means refusal.
    llm_budget_model: str = ""

    @model_validator(mode="after")
    def check_embedding_provider(self) -> Self:
        if self.environment == "production":
            if self.embedding_provider == "local":
                raise ValueError("The Orbita embedding service is for local development only")
            if self.embedding_provider == "fake":
                raise ValueError("The fake embedding provider is for testing only")
            key = (
                self.openai_api_key if self.embedding_provider == "openai" else self.voyage_api_key
            )
            if not key.get_secret_value().strip():
                raise ValueError("The selected embedding provider requires an API key")
        return self


class ApiSettings(Settings):
    jwt_secret: SecretStr = Field(min_length=32)
    request_rls: bool = False
    registration: Literal["open", "invitation"] = "open"
    rate_limit: RateLimits = RateLimits()
    # Without a token /metrics does not exist.
    metrics_token: SecretStr = SecretStr("")
    otlp_traces_endpoint: str = ""
    readiness_timeout_seconds: float = Field(default=2.0, gt=0)

    # Delivers one-time tokens. Without a host only the operator can issue them.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""

    @model_validator(mode="after")
    def check_smtp(self) -> Self:
        if self.smtp_host and not self.smtp_from:
            raise ValueError("SMTP_HOST requires SMTP_FROM")
        if self.smtp_host and self.smtp_security == "none" and self.environment == "production":
            raise ValueError("SMTP_SECURITY=none would expose invitation tokens")
        return self

    @model_validator(mode="after")
    def require_row_policies(self) -> Self:
        if self.environment == "production" and not self.request_rls:
            raise ValueError("REQUEST_RLS must be true in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_api_settings() -> ApiSettings:
    return ApiSettings()


@lru_cache
def get_broker_settings() -> BrokerSettings:
    return BrokerSettings()


@lru_cache
def get_init_settings() -> InitSettings:
    return InitSettings()
