"""Shared limits in Redis: request rates, concurrent requests and outgoing model calls."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from http import HTTPStatus
from time import monotonic
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from redis.commands.core import AsyncScript
from redis.exceptions import RedisError

from app.core.exceptions import AppError
from app.core.metrics import REJECTED, THROTTLE_SECONDS

logger = logging.getLogger(__name__)

# Generic cell rate algorithm. A key holds the time when its allowance is full again.
# Either every rule admits the request and is charged, or none is. Returns the wait in
# milliseconds and the number of the strictest rule.
_ADMIT = """
local time = redis.call('TIME')
local now = time[1] * 1000 + time[2] / 1000
local wait, rule, full = 0, 0, {}
for i, key in ipairs(KEYS) do
  local interval, burst = tonumber(ARGV[2 * i - 1]), tonumber(ARGV[2 * i])
  full[i] = math.max(tonumber(redis.call('GET', key) or now), now) + interval
  local excess = full[i] - now - interval * burst
  if excess > wait then wait, rule = excess, i end
end
if wait > 0.5 then return {math.ceil(wait), rule} end
for i, key in ipairs(KEYS) do
  redis.call('SET', key, string.format('%.3f', full[i]), 'PX', math.ceil(full[i] - now))
end
return {0, 0}
"""

# Every holder has a lease, so a crashed process cannot occupy its slot forever.
_ENTER = """
local time = redis.call('TIME')
local now = time[1] * 1000 + math.floor(time[2] / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then return 0 end
redis.call('ZADD', KEYS[1], now + ARGV[2], ARGV[3])
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return 1
"""
_SLOT_LEASE_MS = 180_000
_BYPASS_SECONDS = 5


class RateLimitedError(AppError):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "rate_limited"

    def __init__(self, retry_after: float) -> None:
        super().__init__("Too many requests. Try again later")
        self.retry_after = retry_after


class TooManyConcurrentError(AppError):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "too_many_concurrent_requests"
    retry_after = 2

    def __init__(self) -> None:
        super().__init__("Too many questions are being answered in this workspace")


@dataclass(frozen=True)
class Rule:
    name: str
    subject: object
    per_minute: int


class RequestLimiter:
    """Admit requests without limits while Redis is down.

    Spending limits live in PostgreSQL and keep working in that case.
    """

    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._admit = redis.register_script(_ADMIT)
        self._enter = redis.register_script(_ENTER)
        self._bypass_until = 0.0

    async def check(self, *rules: Rule) -> None:
        keys = [f"rate:{rule.name}:{rule.subject}" for rule in rules]
        arguments = [
            value for rule in rules for value in (60_000 / rule.per_minute, rule.per_minute)
        ]
        result = await self._call(self._admit, keys, arguments)
        if result is not None and result[0] > 0:
            REJECTED.labels(rules[result[1] - 1].name).inc()
            raise RateLimitedError(result[0] / 1000)

    @asynccontextmanager
    async def slot(self, name: str, subject: object, limit: int) -> AsyncIterator[None]:
        key, holder = f"slots:{name}:{subject}", uuid4().hex
        entered = await self._call(self._enter, [key], [limit, _SLOT_LEASE_MS, holder])
        if entered == 0:
            REJECTED.labels(f"concurrent_{name}").inc()
            raise TooManyConcurrentError
        try:
            yield
        finally:
            if entered:
                with suppress(RedisError):
                    await self._redis.zrem(key, holder)

    async def _call(self, script: AsyncScript, keys: list[str], arguments: list[Any]) -> Any:
        if monotonic() < self._bypass_until:
            return None
        try:
            return await script(keys, arguments)
        except RedisError:
            self._bypass_until = monotonic() + _BYPASS_SECONDS
            logger.warning("limits_unavailable")
            return None


class NoCapacityError(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__("No free slot within the provider's rate limit")
        self.retry_after = retry_after


class Throttle:
    """Keep all processes together within the rate limit of one provider account.

    Background calls may only use half of the burst allowance. While users keep asking,
    the allowance stays below that mark and background work waits.
    """

    def __init__(self, redis: Redis, account: str, per_minute: int) -> None:
        self._admit = redis.register_script(_ADMIT)
        self._key = f"throttle:{account}"
        self._burst = per_minute // 10
        # A full burst followed by a steady flow still fits into any 60 seconds.
        self._interval = 60_000 / (per_minute - self._burst)

    async def acquire(self, *, background: bool, max_wait: float) -> None:
        start = monotonic()
        burst = max(1, self._burst // 2) if background else self._burst
        while True:
            try:
                wait_ms, _ = await self._admit([self._key], [self._interval, burst])
            except RedisError:
                # The provider still enforces its own limit. Only background work can wait.
                logger.warning("throttle_unavailable")
                if background:
                    raise NoCapacityError(5) from None
                return
            waited = monotonic() - start
            if not wait_ms:
                THROTTLE_SECONDS.labels("background" if background else "interactive").observe(
                    waited
                )
                return
            delay = wait_ms / 1000
            if waited + delay > max_wait:
                raise NoCapacityError(delay)
            await asyncio.sleep(delay)
