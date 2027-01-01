"""Retrieve only current, compatible chunks from the authorized workspace."""

from time import perf_counter

from pydantic import TypeAdapter
from sqlalchemy import Float, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents.models import Document, DocumentChunk
from app.modules.search.schemas import (
    RetrievalResponse,
    SearchFilters,
    SearchHit,
    SearchRequest,
    StageTimings,
)
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.modules.workspaces.models import Workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.providers.cache import keys
from app.providers.cache.base import Cache, read_through
from app.rag.embeddings import EmbeddingService

_SETTINGS = TypeAdapter(WorkspaceSettings)
_RESULT = TypeAdapter(tuple[list[SearchHit], bool])


class VectorRetriever:
    def __init__(
        self, session: AsyncSession, embeddings: EmbeddingService, cache: Cache | None = None
    ) -> None:
        self._session = session
        self._embeddings = embeddings
        self._cache = cache

    async def retrieve(self, ctx: WorkspaceContext, body: SearchRequest) -> RetrievalResponse:
        result, _ = await self.retrieve_with_settings(ctx, body)
        return result

    async def retrieve_with_settings(
        self, ctx: WorkspaceContext, body: SearchRequest
    ) -> tuple[RetrievalResponse, WorkspaceSettings]:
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
        self._embeddings.check_model(model)

        async def load_settings() -> WorkspaceSettings:
            raw = await self._session.scalar(
                select(Workspace.settings).where(Workspace.id == ctx.workspace_id)
            )
            await self._session.commit()
            if raw is None:
                raise WorkspaceNotFoundError
            return WorkspaceSettings.model_validate(raw)

        settings = await read_through(
            self._cache,
            keys.workspace_settings(ctx.workspace_id, revision),
            keys.SETTINGS_TTL,
            _SETTINGS,
            load_settings,
        )
        top_k = body.top_k or settings.retrieval_top_k
        options = {
            "top_k": top_k,
            "filters": body.filters.model_dump(mode="json"),
            "mode": settings.search_mode,
            "rerank": settings.reranking_enabled,
        }
        key = keys.retrieval(ctx.workspace_id, version, model, options, body.query)
        embedding_time = 0.0
        before_search = perf_counter()

        async def load_hits() -> tuple[list[SearchHit], bool]:
            nonlocal embedding_time
            before_embedding = perf_counter()
            vector = await self._embeddings.embed_query(ctx.workspace_id, body.query)
            embedding_time = perf_counter() - before_embedding
            result = await self._nearest(ctx, vector, body.filters, top_k)
            await self._session.commit()
            return result

        hits, fallback = await read_through(
            self._cache, key, keys.RETRIEVAL_TTL, _RESULT, load_hits
        )
        end = perf_counter()
        return RetrievalResponse(
            items=hits,
            embedding_model=self._embeddings.model_name,
            top_k=top_k,
            exact_fallback=fallback,
            timings_ms=StageTimings(
                embedding=embedding_time * 1000,
                retrieval=(end - before_search - embedding_time) * 1000,
                total=(end - start) * 1000,
            ),
        ), settings

    async def _nearest(
        self, ctx: WorkspaceContext, vector: list[float], filters: SearchFilters, top_k: int
    ) -> tuple[list[SearchHit], bool]:
        chunk = DocumentChunk
        distance = chunk.embedding.op("<=>", return_type=Float())(vector)
        query = (
            select(
                chunk.id.label("chunk_id"),
                chunk.document_id,
                Document.filename,
                chunk.chunk_index,
                chunk.content,
                chunk.token_count,
                chunk.page_number,
                chunk.section_title,
                chunk.extra.label("metadata"),
                (1.0 - distance).label("score"),
            )
            # The composite FKs guarantee the version belongs to this document.
            .join(Document, Document.current_version_id == chunk.document_version_id)
            .join(Workspace, Workspace.id == chunk.workspace_id)
            .where(
                chunk.workspace_id == ctx.workspace_id,
                chunk.embedding_model == self._embeddings.model_name,
                chunk.embedding_model == Workspace.embedding_model,
                chunk.embedding.is_not(None),
            )
            .limit(top_k)
        )
        if filters.document_ids:
            query = query.where(chunk.document_id.in_(filters.document_ids))
        if filters.filename:
            query = query.where(Document.filename == filters.filename)
        if filters.section_title:
            query = query.where(chunk.section_title == filters.section_title)
        if filters.page_number:
            last_page = func.coalesce(chunk.extra["page_end"].as_integer(), chunk.page_number)
            query = query.where(
                chunk.page_number <= filters.page_number, last_page >= filters.page_number
            )
        if filters.metadata:
            query = query.where(chunk.extra.contains(filters.metadata))

        await self._session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        await self._session.execute(text("SET LOCAL hnsw.ef_search = 100"))
        result = await self._session.execute(query.order_by(distance))
        rows = result.mappings().all()
        fallback = len(rows) < top_k
        if fallback:
            # HNSW can exhaust its scan budget after filtering. Adding zero forces
            # an exact sort over the same eligible rows, including for tiny tenants.
            result = await self._session.execute(query.order_by(distance + 0.0, chunk.id))
            rows = result.mappings().all()
        return [SearchHit(rank=i, **row) for i, row in enumerate(rows, 1)], fallback
