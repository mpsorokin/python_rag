"""The whole search: rewrite, retrieve, rerank. Optional steps can fail without an error."""

import asyncio
import logging
from collections.abc import Awaitable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from time import perf_counter
from typing import Annotated

from fastapi import Depends, Request
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.session import Session
from app.modules.search.schemas import (
    OptionalStage,
    RetrievalResponse,
    SearchHit,
    SearchRequest,
    StageTimings,
)
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.modules.workspaces.models import Workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.providers.cache import keys
from app.providers.cache.base import Cache, RequestCache, read_through
from app.providers.llm.errors import LLMError
from app.rag.embeddings import Embeddings, EmbeddingService
from app.rag.reranking import MAX_CANDIDATES, RERANK_PROMPT, Reranker, reorder
from app.rag.retrieval.base import Retriever
from app.rag.retrieval.hybrid import HybridRetriever
from app.rag.retrieval.keyword import KeywordRetriever
from app.rag.retrieval.vector import VectorRetriever
from app.rag.rewriting import CONTEXTUAL_PROMPT, REWRITE_PROMPT, QueryTransformer

logger = logging.getLogger(__name__)


class _Result(BaseModel):
    hits: list[SearchHit]
    exact_fallback: bool
    rewritten_query: str | None
    degraded: list[OptionalStage]


_SETTINGS = TypeAdapter(WorkspaceSettings)
_RESULT = TypeAdapter(_Result)


def _ttl(result: _Result) -> int:
    return keys.DEGRADED_TTL if result.degraded else keys.RETRIEVAL_TTL


@dataclass(frozen=True)
class Retrieved:
    response: RetrievalResponse
    settings: WorkspaceSettings
    index_version: int


class RetrievalService:
    def __init__(
        self,
        session: AsyncSession,
        sessions: async_sessionmaker[AsyncSession],
        embeddings: EmbeddingService,
        rewriter: QueryTransformer,
        reranker: Reranker,
        settings: Settings,
        cache: Cache | None = None,
    ) -> None:
        self._session = session
        self._embeddings = embeddings
        self._rewriter = rewriter
        self._reranker = reranker
        self._settings = settings
        self._cache = cache
        vector, keyword = VectorRetriever(sessions, embeddings), KeywordRetriever(sessions)
        self._retrievers: dict[str, Retriever] = {
            "vector": vector,
            "keyword": keyword,
            "hybrid": HybridRetriever(vector, keyword),
        }

    async def retrieve(self, ctx: WorkspaceContext, body: SearchRequest) -> RetrievalResponse:
        return (await self.retrieve_with_settings(ctx, body)).response

    async def retrieve_with_settings(
        self, ctx: WorkspaceContext, body: SearchRequest, history: str = ""
    ) -> Retrieved:
        start = perf_counter()
        # Never cache membership, the current index pointer or the settings revision.
        row = (
            await self._session.execute(
                select(
                    Workspace.embedding_model, Workspace.index_version, Workspace.settings_version
                ).where(Workspace.id == ctx.workspace_id)
            )
        ).one_or_none()
        await self._session.commit()
        if row is None:
            raise WorkspaceNotFoundError
        model, version, revision = row
        settings = await self._load_settings(ctx, revision)
        if settings.search_mode != "keyword":
            self._embeddings.check_model(model)

        top_k = body.top_k or settings.retrieval_top_k
        options = {
            "top_k": top_k,
            "candidates": settings.retrieval_top_k,
            "filters": body.filters.model_dump(mode="json"),
            "mode": settings.search_mode,
            "llm": self._settings.llm_utility_model,
            "rerank": settings.reranking_enabled and RERANK_PROMPT,
            "rewrite": (settings.query_rewriting_enabled or bool(history)) and REWRITE_PROMPT,
            "contextual": history and CONTEXTUAL_PROMPT,
            "history": history,
        }
        # Steps that did not run, for example on a cache hit, take no time.
        timings = {"rewriting": 0.0, "embedding": 0.0, "reranking": 0.0}
        before_search = perf_counter()
        result = await read_through(
            self._cache,
            keys.retrieval(ctx.workspace_id, version, model, options, body.query),
            _ttl,
            _RESULT,
            lambda: self._run(ctx, body, settings, top_k, timings, history),
        )
        end = perf_counter()
        return Retrieved(
            RetrievalResponse(
                items=result.hits,
                degraded=result.degraded,
                search_mode=settings.search_mode,
                rewritten_query=result.rewritten_query,
                embedding_model=model,
                top_k=top_k,
                exact_fallback=result.exact_fallback,
                timings_ms=StageTimings(
                    **{name: seconds * 1000 for name, seconds in timings.items()},
                    retrieval=(end - before_search - sum(timings.values())) * 1000,
                    total=(end - start) * 1000,
                ),
            ),
            settings,
            version,
        )

    async def _load_settings(self, ctx: WorkspaceContext, revision: int) -> WorkspaceSettings:
        async def load() -> WorkspaceSettings:
            raw = await self._session.scalar(
                select(Workspace.settings).where(Workspace.id == ctx.workspace_id)
            )
            await self._session.commit()
            if raw is None:
                raise WorkspaceNotFoundError
            return WorkspaceSettings.model_validate(raw)

        key = keys.workspace_settings(ctx.workspace_id, revision)
        return await read_through(self._cache, key, keys.SETTINGS_TTL, _SETTINGS, load)

    async def _run(
        self,
        ctx: WorkspaceContext,
        body: SearchRequest,
        settings: WorkspaceSettings,
        top_k: int,
        timings: dict[str, float],
        history: str = "",
    ) -> _Result:
        degraded: list[OptionalStage] = []
        rewritten: str | None = None
        if history or settings.query_rewriting_enabled:
            with _measure(timings, "rewriting"):
                rewritten = await _attempt(
                    "rewriting",
                    self._rewriter.transform(ctx.workspace_id, body.query, history),
                    self._settings.rewrite_timeout_seconds,
                )
            if rewritten is None:
                degraded.append("rewriting")

        # Merging and reranking need a pool of candidates even if the caller wants a few hits.
        limit = top_k
        if settings.search_mode == "hybrid" or settings.reranking_enabled:
            limit = max(top_k, settings.retrieval_top_k)
        found = await self._retrievers[settings.search_mode].search(
            ctx, rewritten or body.query, body.filters, limit
        )
        timings["embedding"] = found.embedding_seconds

        hits = found.hits
        if settings.reranking_enabled and len(hits) > 1:
            candidates, rest = hits[:MAX_CANDIDATES], hits[MAX_CANDIDATES:]
            with _measure(timings, "reranking"):
                # A follow-up alone may not even name the subject.
                order = await _attempt(
                    "reranking",
                    self._reranker.rank(
                        ctx.workspace_id,
                        rewritten if history and rewritten else body.query,
                        candidates,
                    ),
                    self._settings.rerank_timeout_seconds,
                )
            if order is None:
                degraded.append("reranking")
            else:
                hits = reorder(candidates, order) + rest
        return _Result(
            hits=hits[:top_k],
            exact_fallback=found.exact_fallback,
            rewritten_query=rewritten,
            degraded=degraded,
        )


async def _attempt[T](stage: OptionalStage, call: Awaitable[T], seconds: float) -> T | None:
    """The deadline covers the whole step, including retries and JSON corrections."""
    try:
        async with asyncio.timeout(seconds):
            return await call
    except (LLMError, TimeoutError) as exc:
        code = exc.code if isinstance(exc, LLMError) else "timeout"
        logger.warning("retrieval_degraded", extra={"stage": stage, "code": code})
        return None


@contextmanager
def _measure(timings: dict[str, float], name: str) -> Iterator[None]:
    start = perf_counter()
    try:
        yield
    finally:
        timings[name] = perf_counter() - start


async def get_retrieval(
    request: Request, session: Session, embeddings: Embeddings, cache: RequestCache
) -> RetrievalService:
    state = request.app.state
    return RetrievalService(
        session,
        state.session_factory,
        embeddings,
        state.rewriter,
        state.reranker,
        state.settings,
        cache,
    )


Retrieval = Annotated[RetrievalService, Depends(get_retrieval)]
