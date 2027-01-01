"""Retrieve only current, compatible chunks from the authorized workspace."""

from time import perf_counter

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
from app.modules.workspaces.models import Workspace
from app.modules.workspaces.repository import get_workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.rag.embeddings import EmbeddingService


class VectorRetriever:
    def __init__(self, session: AsyncSession, embeddings: EmbeddingService) -> None:
        self._session = session
        self._embeddings = embeddings

    async def retrieve(self, ctx: WorkspaceContext, body: SearchRequest) -> RetrievalResponse:
        start = perf_counter()
        workspace = await get_workspace(self._session, ctx)
        self._embeddings.check_model(workspace.embedding_model)
        settings = WorkspaceSettings.model_validate(workspace.settings)
        top_k = body.top_k or settings.retrieval_top_k
        # Release the connection during external I/O.
        await self._session.commit()
        before_embedding = perf_counter()
        vector = await self._embeddings.embed_query(
            ctx.workspace_id, body.query, workspace.index_version
        )
        before_search = perf_counter()
        hits, fallback = await self._nearest(ctx, vector, body.filters, top_k)
        end = perf_counter()
        return RetrievalResponse(
            items=hits,
            embedding_model=self._embeddings.model_name,
            top_k=top_k,
            exact_fallback=fallback,
            timings_ms=StageTimings(
                embedding=(before_search - before_embedding) * 1000,
                retrieval=(end - before_search) * 1000,
                total=(end - start) * 1000,
            ),
        )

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
