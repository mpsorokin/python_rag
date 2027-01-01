"""Batch, cache and meter embedding calls for both indexing and retrieval."""

import asyncio
import random
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
from itertools import batched
from time import perf_counter
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.usage.models import LLMUsage
from app.providers.embeddings.base import (
    EmbeddingBatch,
    EmbeddingError,
    EmbeddingProvider,
    ModelMismatchError,
)
from app.providers.embeddings.cache import EmbeddingCache, MemoryEmbeddingCache
from app.providers.embeddings.providers import InputType, create_provider
from app.rag.tokens import count_tokens


class EmbeddingInputError(AppError):
    status_code = 422
    code = "embedding_input_too_long"


def _retry_after(header: str | None) -> float:
    if header is None:
        return 0
    try:
        return max(0.0, float(header))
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
        record: Callable[[LLMUsage], Awaitable[None]],
        *,
        concurrency: int = 4,
        batch_tokens: int = 32_000,
        timeout: float = 20,
    ) -> None:
        self.provider = provider
        self._cache = cache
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

    async def embed_documents(self, workspace_id: UUID, texts: list[str]) -> list[list[float]]:
        return await self._embed(workspace_id, texts, "document")

    async def embed_query(self, workspace_id: UUID, text: str, index_version: int) -> list[float]:
        return (await self._embed(workspace_id, [text], "query", index_version))[0]

    async def _embed(
        self, workspace_id: UUID, texts: list[str], kind: InputType, version: int = 0
    ) -> list[list[float]]:
        prefix = f"{workspace_id}:{self.model_name}:{self.provider.dimensions}:{kind}:{version}"
        keys = [f"{prefix}:{sha256(text.encode()).hexdigest()}" for text in texts]
        found: dict[str, list[float]] = {}
        missing: dict[str, str] = {}
        for key, text in zip(keys, texts, strict=True):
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
                    *(self._fetch(workspace_id, batch, kind) for batch in group),
                    return_exceptions=True,
                )
                for result in results:
                    if isinstance(result, BaseException):
                        raise result
                    found.update(result)
        return [found[key] for key in keys]

    def _batches(self, missing: dict[str, str]) -> Iterator[dict[str, str]]:
        batch: dict[str, str] = {}
        total = 0
        for key, text in missing.items():
            tokens = count_tokens(text)
            if tokens > min(self.provider.max_input_tokens, self._batch_tokens):
                raise EmbeddingInputError("Text exceeds the embedding token limit")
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
        vectors = dict(zip(batch, result.vectors, strict=True))
        for key, vector in vectors.items():
            await self._cache.put(key, vector)
        return vectors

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
        raise EmbeddingError("Embedding provider temporarily unavailable")


def create_embeddings(
    settings: Settings, client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
) -> EmbeddingService:
    async def record(usage: LLMUsage) -> None:
        # Keep billed calls even if a later batch or publication fails.
        async with sessions.begin() as session:
            session.add(usage)

    return EmbeddingService(
        create_provider(settings, client),
        MemoryEmbeddingCache(),
        record,
        concurrency=settings.embedding_concurrency,
        batch_tokens=settings.embedding_batch_tokens,
        timeout=settings.embedding_timeout_seconds,
    )


async def get_embeddings(request: Request) -> EmbeddingService:
    service: EmbeddingService = request.app.state.embeddings
    return service


Embeddings = Annotated[EmbeddingService, Depends(get_embeddings)]
