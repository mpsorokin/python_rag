from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Annotated, Protocol

from fastapi import Depends, Request
from pydantic import TypeAdapter, ValidationError

from app.core.metrics import CACHE_REQUESTS

_NAMES = {"emb": "embedding", "ret": "retrieval", "llm": "answer", "ws": "settings"}


class Cache(Protocol):
    async def get(self, key: str) -> bytes | None: ...

    async def set(self, key: str, value: bytes, ttl: int) -> None: ...

    def lock(self, key: str) -> AbstractAsyncContextManager[bool]: ...


async def read_through[T](
    cache: Cache | None,
    key: str,
    ttl: int | Callable[[T], int],
    codec: TypeAdapter[T],
    load: Callable[[], Awaitable[T]],
) -> T:
    if cache is None:
        return await load()

    async def read() -> T | None:
        raw = await cache.get(key)
        if raw is not None:
            try:
                return codec.validate_json(raw)
            except ValidationError:
                return None
        return None

    name = _NAMES.get(key.split(":", 1)[0], "other")
    value = await read()
    if value is not None:
        CACHE_REQUESTS.labels(name, "hit").inc()
        return value
    async with cache.lock(key) as acquired:
        if not acquired:
            CACHE_REQUESTS.labels(name, "miss").inc()
            return await load()
        # A concurrent request may have populated the cache while we waited.
        value = await read()
        CACHE_REQUESTS.labels(name, "miss" if value is None else "hit").inc()
        if value is None:
            value = await load()
            seconds = ttl(value) if callable(ttl) else ttl
            if seconds > 0:
                await cache.set(key, codec.dump_json(value), seconds)
        return value


async def get_cache(request: Request) -> Cache:
    cache: Cache = request.app.state.cache
    return cache


RequestCache = Annotated[Cache, Depends(get_cache)]
