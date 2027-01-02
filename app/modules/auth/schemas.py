from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, SecretStr

from app.core.security import ACCESS_TTL

NormalizedEmail = Annotated[EmailStr, AfterValidator(str.lower)]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: NormalizedEmail
    password: SecretStr = Field(min_length=1, max_length=256)


class Registration(Credentials):
    password: SecretStr = Field(min_length=8, max_length=256)
    invitation: SecretStr | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Одноразовый токен из приглашения. Обязателен при закрытой регистрации",
    )


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: SecretStr = Field(min_length=1, max_length=256)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    email_verified: bool
    created_at: datetime


class TokenPair(BaseModel):
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int = int(ACCESS_TTL.total_seconds())
