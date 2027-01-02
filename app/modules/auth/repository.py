from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AccessClaims
from app.modules.auth.models import RefreshToken, User


async def insert_user(session: AsyncSession, email: str, password_hash: str) -> User | None:
    return await session.scalar(
        insert(User)
        .values(email=email, password_hash=password_hash)
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    )


async def user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == email))


async def lock_user(session: AsyncSession, email: str) -> User | None:
    # Writers of memberships only need the key of this row and must not wait.
    return await session.scalar(
        select(User)
        .where(User.email == email)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )


async def user_for_session(session: AsyncSession, claims: AccessClaims) -> User | None:
    return await session.scalar(
        select(User)
        .join(RefreshToken)
        .where(
            User.id == claims.user_id,
            User.blocked_at.is_(None),
            RefreshToken.family_id == claims.family_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > datetime.now(UTC),
        )
    )


async def lock_session(session: AsyncSession, digest: str) -> RefreshToken | None:
    # Lock a stable row shared by every generation, including previously rotated tokens.
    # A separate SELECT then sees any rotation committed while we waited for the lock.
    user_id = await session.scalar(
        select(User.id)
        .join(RefreshToken)
        .where(RefreshToken.token_hash == digest, User.blocked_at.is_(None))
        .with_for_update(of=User)
    )
    if user_id is None:
        return None
    return await session.get(RefreshToken, digest)


async def revoke_family(session: AsyncSession, family_id: UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


async def revoke_sessions(session: AsyncSession, user_id: UUID | None = None) -> None:
    """End every session of one user, or of all users."""
    statement = update(RefreshToken).where(RefreshToken.revoked_at.is_(None))
    if user_id is not None:
        statement = statement.where(RefreshToken.user_id == user_id)
    await session.execute(statement.values(revoked_at=datetime.now(UTC)))
