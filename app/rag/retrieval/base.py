"""What every search method shares: eligible rows, filters and the result type."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import ColumnElement, RowMapping, Select, func, select

from app.modules.documents.models import Document, DocumentChunk
from app.modules.search.schemas import SearchFilters, SearchHit, StageRanks
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Workspace


@dataclass(frozen=True)
class Found:
    hits: list[SearchHit]
    # The version of each document that the search has seen.
    versions: dict[UUID, UUID]
    exact_fallback: bool = False
    embedding_seconds: float = 0


class Retriever(Protocol):
    async def search(
        self, ctx: WorkspaceContext, query: str, filters: SearchFilters, limit: int
    ) -> Found: ...


def eligible_chunks(
    ctx: WorkspaceContext, filters: SearchFilters, score: ColumnElement[float]
) -> Select[*tuple[Any, ...]]:
    """Select current, compatible chunks of the authorized workspace."""
    chunk = DocumentChunk
    query: Select[*tuple[Any, ...]] = (
        select(
            chunk.id.label("chunk_id"),
            chunk.document_id,
            chunk.document_version_id,
            Document.filename,
            chunk.chunk_index,
            chunk.content,
            chunk.token_count,
            chunk.page_number,
            chunk.section_title,
            chunk.extra.label("metadata"),
            score.label("score"),
        )
        # The composite FKs guarantee the version belongs to this document.
        .join(Document, Document.current_version_id == chunk.document_version_id)
        .join(Workspace, Workspace.id == chunk.workspace_id)
        .where(
            chunk.workspace_id == ctx.workspace_id,
            chunk.embedding_model == Workspace.embedding_model,
        )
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
    return query


def to_found(rows: Iterable[RowMapping], stage: str, **values: Any) -> Found:
    hits: list[SearchHit] = []
    versions: dict[UUID, UUID] = {}
    for rank, row in enumerate(rows, 1):
        hits.append(SearchHit(rank=rank, ranks=StageRanks(**{stage: rank}), **row))
        versions[row["document_id"]] = row["document_version_id"]
    return Found(hits, versions, **values)
