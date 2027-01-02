"""Semantic search with pgvector."""

from collections.abc import Sequence
from time import perf_counter

from sqlalchemy import Float, RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.tracing import span
from app.modules.documents.models import DocumentChunk
from app.modules.search.schemas import SearchFilters
from app.modules.workspaces.dependencies import WorkspaceContext
from app.rag.embeddings import EmbeddingService
from app.rag.retrieval.base import Found, Retriever, eligible_chunks, to_found


class VectorRetriever(Retriever):
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], embeddings: EmbeddingService
    ) -> None:
        self._sessions = sessions
        self._embeddings = embeddings

    async def search(
        self, ctx: WorkspaceContext, query: str, filters: SearchFilters, limit: int
    ) -> Found:
        start = perf_counter()
        # Do not hold a connection while the provider responds.
        with span("embedding"):
            vector = await self._embeddings.embed_query(ctx.workspace_id, query)
        embedding_seconds = perf_counter() - start
        rows, fallback = await self._nearest(ctx, vector, filters, limit)
        return to_found(
            rows, "vector", exact_fallback=fallback, embedding_seconds=embedding_seconds
        )

    async def _nearest(
        self, ctx: WorkspaceContext, vector: list[float], filters: SearchFilters, limit: int
    ) -> tuple[Sequence[RowMapping], bool]:
        chunk = DocumentChunk
        distance = chunk.embedding.op("<=>", return_type=Float())(vector)
        query = (
            eligible_chunks(ctx, filters, 1.0 - distance)
            .where(
                chunk.embedding_model == self._embeddings.model_name, chunk.embedding.is_not(None)
            )
            .limit(limit)
        )
        async with self._sessions() as session:
            await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
            await session.execute(text("SET LOCAL hnsw.ef_search = 100"))
            result = await session.execute(query.order_by(distance))
            rows = result.mappings().all()
            fallback = len(rows) < limit
            if fallback:
                # HNSW can exhaust its scan budget after filtering. Adding zero forces
                # an exact sort over the same eligible rows, including for tiny tenants.
                result = await session.execute(query.order_by(distance + 0.0, chunk.id))
                rows = result.mappings().all()
        return rows, fallback
