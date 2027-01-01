"""Application settings from the environment and .env."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    # Ignore variables used only by Docker Compose.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    jwt_secret: SecretStr = Field(min_length=32)

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str

    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_password: SecretStr

    s3_endpoint_url: str
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr
    s3_secret_key: SecretStr
    s3_bucket: str

    embedding_provider: Literal["openai", "voyage", "fake"] = "openai"
    openai_api_key: SecretStr = SecretStr("")
    voyage_api_key: SecretStr = SecretStr("")
    embedding_concurrency: int = Field(default=4, ge=1, le=32)
    embedding_batch_tokens: int = Field(default=32_000, ge=1, le=300_000)
    embedding_timeout_seconds: float = Field(default=20, gt=0)

    readiness_timeout_seconds: float = Field(default=2.0, gt=0)

    @model_validator(mode="after")
    def check_embedding_provider(self) -> Self:
        if self.environment == "production":
            if self.embedding_provider == "fake":
                raise ValueError("The fake embedding provider is for testing only")
            key = (
                self.openai_api_key if self.embedding_provider == "openai" else self.voyage_api_key
            )
            if not key.get_secret_value().strip():
                raise ValueError("The selected embedding provider requires an API key")
        return self

    @model_validator(mode="after")
    def check_jwt_secret(self) -> Self:
        if self.environment == "production" and self.jwt_secret.get_secret_value().startswith(
            "local-dev-only"
        ):
            raise ValueError("Replace the JWT_SECRET value from .env.example")
        return self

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
