from collections import OrderedDict
from time import monotonic
from typing import Protocol


class EmbeddingCache(Protocol):
    async def get(self, key: str) -> list[float] | None: ...

    async def put(self, key: str, vector: list[float]) -> None: ...


class MemoryEmbeddingCache:
    """Process-local LRU. Keys contain digests, never the source text."""

    def __init__(self, capacity: int = 512, ttl_seconds: int = 86400) -> None:
        self._items: OrderedDict[str, tuple[float, list[float]]] = OrderedDict()
        self._capacity = capacity
        self._ttl = ttl_seconds

    async def get(self, key: str) -> list[float] | None:
        item = self._items.pop(key, None)
        if item is None or item[0] <= monotonic():
            return None
        self._items[key] = item
        return item[1]

    async def put(self, key: str, vector: list[float]) -> None:
        self._items[key] = monotonic() + self._ttl, vector
        self._items.move_to_end(key)
        if len(self._items) > self._capacity:
            self._items.popitem(last=False)
