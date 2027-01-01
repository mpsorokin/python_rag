import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from time import monotonic

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from app.core.config import Settings

logger = logging.getLogger(__name__)


def create_redis(settings: Settings) -> Redis:
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_cache_db,
        password=settings.redis_password.get_secret_value(),
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
        retry=Retry(NoBackoff(), 0),
    )


class RedisCache:
    """Bypass the cache briefly after a failure, including lock acquisition."""

    def __init__(self, client: Redis, *, lock_seconds: float = 120) -> None:
        self._client = client
        self._lock_seconds = lock_seconds
        self._retry_after = 0.0

    def _unavailable(self) -> None:
        self._retry_after = monotonic() + 5
        logger.warning("cache_unavailable")

    async def get(self, key: str) -> bytes | None:
        if monotonic() >= self._retry_after:
            try:
                value = await self._client.get(key)
                if isinstance(value, bytes):
                    return value
            except RedisError:
                self._unavailable()
        return None

    async def set(self, key: str, value: bytes, ttl: int) -> None:
        if monotonic() >= self._retry_after:
            try:
                await self._client.set(key, value, ex=ttl)
            except RedisError:
                self._unavailable()

    @asynccontextmanager
    async def lock(self, key: str) -> AsyncIterator[bool]:
        if monotonic() < self._retry_after:
            yield False
            return
        lock = self._client.lock(
            f"lock:{key}", timeout=self._lock_seconds, blocking_timeout=self._lock_seconds
        )
        try:
            acquired = await lock.acquire()
        except RedisError:
            self._unavailable()
            acquired = False
        try:
            yield acquired
        finally:
            if acquired:
                with suppress(RedisError):
                    await lock.release()
