"""Password verification and token primitives."""

import asyncio
import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import SecretStr

ACCESS_TTL = timedelta(minutes=15)
REFRESH_TTL = timedelta(days=30)
_ALGORITHM = "HS256"
_hasher = PasswordHasher()


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password_hash: str, password: str) -> bool:
    try:
        return await asyncio.to_thread(_hasher.verify, password_hash, password)
    except VerifyMismatchError:
        return False


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def refresh_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class AccessClaims:
    user_id: UUID
    family_id: UUID


def create_access_token(user_id: UUID, family_id: UUID, secret: SecretStr) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "sid": str(family_id),
            "jti": str(uuid4()),
            "iat": now,
            "exp": now + ACCESS_TTL,
        },
        secret.get_secret_value(),
        algorithm=_ALGORITHM,
    )


def decode_access_token(token: str, secret: SecretStr) -> AccessClaims | None:
    try:
        payload = jwt.decode(
            token,
            secret.get_secret_value(),
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "sid", "jti", "iat", "exp"]},
        )
        return AccessClaims(UUID(payload["sub"]), UUID(str(payload["sid"])))
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        return None
