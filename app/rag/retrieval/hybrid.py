"""Run both searches at once and merge them by rank."""

from asyncio import gather
from collections.abc import Hashable, Sequence

from app.modules.search.schemas import SearchFilters, StageRanks
from app.modules.workspaces.dependencies import WorkspaceContext
from app.rag.retrieval.base import Found, Retriever

RRF_K = 60


def reciprocal_rank_fusion[T: Hashable](
    rankings: Sequence[Sequence[T]], k: int = RRF_K
) -> list[tuple[T, float]]:
    """Sum 1 / (k + rank) over the lists. Ties keep the order of first appearance."""
    scores: dict[T, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return sorted(scores.items(), key=lambda entry: -entry[1])


def fuse(vector: Found, keyword: Found, limit: int) -> Found:
    versions = keyword.versions | vector.versions
    # A document can be republished between the two searches. Use one version of it.
    matching = [
        hit
        for hit in keyword.hits
        if keyword.versions[hit.document_id] == versions[hit.document_id]
    ]
    vector_hits = {hit.chunk_id: hit for hit in vector.hits}
    keyword_hits = {hit.chunk_id: hit for hit in matching}
    hits = []
    fused = reciprocal_rank_fusion([list(vector_hits), list(keyword_hits)])
    for rank, (chunk_id, score) in enumerate(fused[:limit], 1):
        by_vector, by_keyword = vector_hits.get(chunk_id), keyword_hits.get(chunk_id)
        ranks = StageRanks(
            vector=by_vector and by_vector.rank,
            keyword=by_keyword and by_keyword.rank,
            fused=rank,
        )
        hit = by_vector or keyword_hits[chunk_id]
        hits.append(hit.model_copy(update={"score": score, "rank": rank, "ranks": ranks}))
    return Found(hits, versions, vector.exact_fallback, vector.embedding_seconds)


def merge_queries(results: list[Found], limit: int) -> Found:
    versions = {}
    for result in reversed(results):
        versions.update(result.versions)
    rankings = [
        [h.chunk_id for h in r.hits if r.versions[h.document_id] == versions[h.document_id]]
        for r in results
    ]
    hits = {h.chunk_id: h for r in reversed(results) for h in r.hits}
    ordered = []
    for rank, (key, score) in enumerate(reciprocal_rank_fusion(rankings)[:limit], 1):
        hit = hits[key]
        ranks = hit.ranks.model_copy(update={"fused": rank})
        ordered.append(hit.model_copy(update={"score": score, "rank": rank, "ranks": ranks}))
    return Found(ordered, versions)


class HybridRetriever(Retriever):
    """Each search opens its own session, because one session cannot run two queries at once."""

    def __init__(self, vector: Retriever, keyword: Retriever) -> None:
        self._vector = vector
        self._keyword = keyword

    async def search(
        self, ctx: WorkspaceContext, query: str, filters: SearchFilters, limit: int
    ) -> Found:
        # Let both finish before raising, so that no query outlives the request.
        vector, keyword = await gather(
            self._vector.search(ctx, query, filters, limit),
            self._keyword.search(ctx, query, filters, limit),
            return_exceptions=True,
        )
        if isinstance(vector, BaseException):
            raise vector
        if isinstance(keyword, BaseException):
            raise keyword
        return fuse(vector, keyword, limit)
