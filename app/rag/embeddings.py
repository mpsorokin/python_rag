"""Batch, cache and meter embedding calls for both indexing and retrieval."""

import asyncio
import math
import random
from collections.abc import Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from itertools import batched
from time import perf_counter
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Depends, Request
from pydantic import Field, FiniteFloat, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.usage.budget import Budget
from app.modules.usage.models import LLMUsage
from app.modules.usage.service import UsageRecorder, usage_recorder
from app.modules.workspaces.recipients import recipient_policy
from app.providers.cache import keys
from app.providers.cache.base import Cache, read_through
from app.providers.embeddings.base import (
    EmbeddingBatch,
    EmbeddingError,
    EmbeddingProvider,
    EmbeddingRecipientError,
    ModelMismatchError,
    TransientEmbeddingError,
)
from app.providers.embeddings.cache import EmbeddingCache, MemoryEmbeddingCache
from app.providers.embeddings.providers import InputType, create_provider
from app.providers.recipients import RecipientPolicy, allows
from app.rag.tokens import count_tokens

_VECTOR = TypeAdapter(Annotated[list[FiniteFloat], Field(min_length=1024, max_length=1024)])


class EmbeddingInputError(AppError):
    status_code = 422
    code = "embedding_input_too_long"


def _retry_after(header: str | None) -> float:
    if header is None:
        return 0
    try:
        seconds = float(header)
        return max(0.0, seconds) if math.isfinite(seconds) else 0
    except ValueError:
        try:
            return (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return 0


class EmbeddingService:
    def __init__(
        self,
        provider: EmbeddingProvider,
        cache: EmbeddingCache,
        record: UsageRecorder,
        *,
        concurrency: int = 4,
        batch_tokens: int = 32_000,
        timeout: float = 20,
        query_cache: Cache | None = None,
        budget: Budget | None = None,
        policy: RecipientPolicy | None = None,
    ) -> None:
        self.provider = provider
        self._budget = budget
        self._policy = policy
        self._cache = cache
        self._query_cache = query_cache
        self._record = record
        self._slots = asyncio.Semaphore(concurrency)
        self._concurrency = concurrency
        self._batch_tokens = batch_tokens
        self._timeout = timeout

    @property
    def model_name(self) -> str:
        return self.provider.model_name

    def check_model(self, model: str) -> None:
        if model != self.model_name:
            raise ModelMismatchError

    async def embed_query(self, workspace_id: UUID, text: str) -> list[float]:
        key = keys.embedding(
            workspace_id, self.model_name, self.provider.dimensions, text, query=True
        )

        async def load() -> list[float]:
            await asyncio.to_thread(self._check_length, text)
            return (await self._fetch(workspace_id, {key: text}, "query"))[key]

        if self._query_cache is not None:
            return await read_through(self._query_cache, key, keys.QUERY_TTL, _VECTOR, load)
        # Standalone scripts can run without a Redis client.
        cached = await self._cache.get(key)
        if cached is None:
            cached = await load()
            await self._cache.put(key, cached)
        return cached

    async def embed_documents(self, workspace_id: UUID, texts: list[str]) -> list[list[float]]:
        digests = [
            keys.embedding(
                workspace_id, self.model_name, self.provider.dimensions, text, query=False
            )
            for text in texts
        ]
        found: dict[str, list[float]] = {}
        missing: dict[str, str] = {}
        for key, text in zip(digests, texts, strict=True):
            if key in found or key in missing:
                continue
            cached = await self._cache.get(key)
            if cached is None:
                missing[key] = text
            else:
                found[key] = cached

        if missing:
            batches = await asyncio.to_thread(lambda: list(self._batches(missing)))
            for group in batched(batches, self._concurrency):
                # Finish metering outstanding requests even if another batch fails.
                results = await asyncio.gather(
                    *(self._fetch(workspace_id, batch, "document") for batch in group),
                    return_exceptions=True,
                )
                for result in results:
                    if isinstance(result, BaseException):
                        raise result
                    for key, vector in result.items():
                        await self._cache.put(key, vector)
                    found.update(result)
        return [found[key] for key in digests]

    def _check_length(self, text: str) -> int:
        tokens = count_tokens(text)
        if tokens > min(self.provider.max_input_tokens, self._batch_tokens):
            raise EmbeddingInputError("Text exceeds the embedding token limit")
        return tokens

    def _batches(self, missing: dict[str, str]) -> Iterator[dict[str, str]]:
        batch: dict[str, str] = {}
        total = 0
        for key, text in missing.items():
            tokens = self._check_length(text)
            if len(batch) >= self.provider.max_batch or total + tokens > self._batch_tokens:
                yield batch
                batch, total = {}, 0
            batch[key] = text
            total += tokens
        if batch:
            yield batch

    async def _fetch(
        self, workspace_id: UUID, batch: dict[str, str], kind: InputType
    ) -> dict[str, list[float]]:
        # The only way to the provider, for documents and for queries.
        if self._policy is not None and not allows(
            await self._policy(workspace_id), self.provider.vendor
        ):
            raise EmbeddingRecipientError
        if self._budget is None:
            return await self._metered(workspace_id, batch, kind)
        # A token is never shorter than one UTF-8 byte.
        size = sum(len(text.encode()) for text in batch.values())
        amount = self.provider.usd_per_million * size / 1_000_000
        async with self._budget.hold(workspace_id, amount):
            return await self._metered(workspace_id, batch, kind)

    async def _metered(
        self, workspace_id: UUID, batch: dict[str, str], kind: InputType
    ) -> dict[str, list[float]]:
        start = perf_counter()
        result = await self._request(list(batch.values()), kind)
        if result.input_tokens is not None:
            await self._record(
                LLMUsage(
                    workspace_id=workspace_id,
                    operation="embedding",
                    model=self.model_name,
                    input_tokens=result.input_tokens,
                    output_tokens=0,
                    cost_usd=self.provider.usd_per_million * result.input_tokens / 1_000_000,
                    latency_ms=round((perf_counter() - start) * 1000),
                )
            )
        return dict(zip(batch, result.vectors, strict=True))

    async def _request(self, texts: list[str], kind: InputType) -> EmbeddingBatch:
        for attempt in range(3):
            retry_after = 0.0
            try:
                async with self._slots, asyncio.timeout(self._timeout):
                    if kind == "query":
                        return await self.provider.embed_query(texts[0])
                    return await self.provider.embed_documents(texts)
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status != 429 and not 500 <= status < 600:
                    raise EmbeddingError(
                        f"Embedding provider rejected request ({status})"
                    ) from None
                retry_after = _retry_after(exc.response.headers.get("Retry-After"))
            except (
                TimeoutError,
                httpx.TimeoutException,
                httpx.NetworkError,
                httpx.RemoteProtocolError,
                httpx.ProxyError,
            ):
                pass
            except httpx.HTTPError:
                raise EmbeddingError("Embedding request failed") from None
            if attempt == 2 or retry_after > self._timeout:
                break
            jitter = random.uniform(0, 0.25)  # noqa: S311 - retry jitter only
            await asyncio.sleep(max(retry_after, 0.25 * 2**attempt + jitter))
        raise TransientEmbeddingError(retry_after)


def create_embeddings(
    settings: Settings,
    client: httpx.AsyncClient,
    sessions: async_sessionmaker[AsyncSession],
    *,
    query_cache: Cache | None = None,
) -> EmbeddingService:
    return EmbeddingService(
        create_provider(settings, client),
        MemoryEmbeddingCache(),
        usage_recorder(sessions, settings),
        concurrency=settings.embedding_concurrency,
        batch_tokens=settings.embedding_batch_tokens,
        timeout=settings.embedding_timeout_seconds,
        query_cache=query_cache,
        budget=Budget(sessions, settings),
        policy=recipient_policy(sessions),
    )


async def get_embeddings(request: Request) -> EmbeddingService:
    service: EmbeddingService = request.app.state.embeddings
    return service


Embeddings = Annotated[EmbeddingService, Depends(get_embeddings)]
