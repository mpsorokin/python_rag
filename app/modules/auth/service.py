from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID, uuid4

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import ApiSettings
from app.core.exceptions import AppError
from app.modules.auth import repository
from app.modules.auth.models import RefreshToken, User
from app.modules.auth.schemas import Credentials, Registration, TokenPair
from app.modules.invitations import service as invitations


class EmailInUseError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "email_in_use"


class InvalidCredentialsError(AppError):
    status_code = HTTPStatus.UNAUTHORIZED
    code = "invalid_credentials"


class InvalidRefreshError(AppError):
    status_code = HTTPStatus.UNAUTHORIZED
    code = "invalid_refresh_token"


class InvitationRequiredError(AppError):
    status_code = HTTPStatus.FORBIDDEN
    code = "invitation_required"


async def register(session: AsyncSession, body: Registration, settings: ApiSettings) -> User:
    token = body.invitation.get_secret_value() if body.invitation else None
    if token is None and settings.registration == "invitation":
        raise InvitationRequiredError("Registration requires an invitation")
    password_hash = await security.hash_password(body.password.get_secret_value())
    if token is not None:
        # Check the token first, so that only its holder learns whether the account exists.
        await invitations.find(session, token, body.email)
    user = await repository.insert_user(session, body.email, password_hash)
    if user is None and token is not None:
        user = await _reclaim(session, body.email, password_hash)
    if user is None:
        raise EmailInUseError("Email is already registered")
    if token is None:
        await session.commit()
    else:
        await invitations.accept(session, user, token, row_policies=settings.request_rls)
    return user


async def _reclaim(session: AsyncSession, email: str, password_hash: str) -> User | None:
    """Anyone could have taken an address before it was verified. The token proves ownership."""
    user = await repository.lock_user(session, email)
    if user is None or user.email_verified or user.blocked_at:
        return None
    user.password_hash = password_hash
    await repository.revoke_sessions(session, user.id)
    return user


async def _issue_pair(
    session: AsyncSession, secret: SecretStr, user_id: UUID, family_id: UUID, expires_at: datetime
) -> TokenPair:
    refresh_token = security.new_token()
    session.add(
        RefreshToken(
            token_hash=security.token_digest(refresh_token),
            family_id=family_id,
            user_id=user_id,
            expires_at=expires_at,
        )
    )
    access_token = security.create_access_token(user_id, family_id, secret)
    await session.commit()
    return TokenPair(access_token=access_token, refresh_token=refresh_token)


async def login(
    session: AsyncSession, body: Credentials, secret: SecretStr, dummy_hash: str
) -> TokenPair:
    user = await repository.user_by_email(session, body.email)
    # Both failure paths perform one Argon2 verification with the same cost parameters.
    password_hash = user.password_hash if user else dummy_hash
    valid = await security.verify_password(password_hash, body.password.get_secret_value())
    if not valid or user is None or user.blocked_at:
        raise InvalidCredentialsError("Incorrect email or password")
    return await _issue_pair(
        session, secret, user.id, uuid4(), datetime.now(UTC) + security.REFRESH_TTL
    )


async def rotate(session: AsyncSession, token: str, secret: SecretStr) -> TokenPair:
    previous = await repository.lock_session(session, security.token_digest(token))
    now = datetime.now(UTC)
    if previous is None or previous.expires_at <= now:
        raise InvalidRefreshError("Invalid refresh token")
    if previous.revoked_at is not None:
        await repository.revoke_family(session, previous.family_id)
        # Persist revocation even though the request will fail.
        await session.commit()
        raise InvalidRefreshError("Invalid refresh token")

    previous.revoked_at = now
    await session.flush()
    return await _issue_pair(
        session, secret, previous.user_id, previous.family_id, previous.expires_at
    )


async def logout(session: AsyncSession, token: str) -> None:
    previous = await repository.lock_session(session, security.token_digest(token))
    if previous is not None:
        await repository.revoke_family(session, previous.family_id)
        await session.commit()
