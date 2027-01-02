"""Bounded search decisions and a query-local entity graph with chunk provenance."""

import re
from collections.abc import Sequence
from dataclasses import replace
from itertools import combinations

from app.modules.search.schemas import GraphEdge, SearchFilters, SearchHit
from app.modules.workspaces.dependencies import WorkspaceContext
from app.rag.identifiers import find_identifiers
from app.rag.retrieval.base import Found, Retriever
from app.rag.retrieval.hybrid import merge_queries
from app.rag.strategy import complex_question

_NAME = re.compile(r"\b[A-ZА-ЯЁ][a-zа-яё]{2,}\b")


def entities(text: str) -> list[str]:
    names = [*find_identifiers(text), *_NAME.findall(text)]
    return list(dict.fromkeys(n for n in names if len(n) <= 64 and not n.isdigit()))[:8]


def edges(hits: Sequence[SearchHit]) -> list[GraphEdge]:
    return [
        GraphEdge(source=a, target=b, chunk_id=hit.chunk_id)
        for hit in hits[:10]
        for a, b in combinations(entities(hit.content), 2)
    ]


async def explore(
    keyword: Retriever,
    ctx: WorkspaceContext,
    query: str,
    filters: SearchFilters,
    limit: int,
    seed: Found,
) -> tuple[Found, list[str]]:
    # Only follow entities sharing a passage with a query entity. One hop, two lookups.
    roots = {item.casefold() for item in entities(query)}
    linked: dict[str, None] = {}
    for edge in edges(seed.hits):
        for start, end in ((edge.source, edge.target), (edge.target, edge.source)):
            if start.casefold() in roots and end.casefold() not in roots:
                linked[end] = None
    neighbors = list(linked)[:2]
    if not neighbors:
        return seed, []
    results = [await keyword.search(ctx, term, filters, limit) for term in neighbors]
    merged = merge_queries([seed, *results], limit)
    return replace(
        merged, embedding_seconds=seed.embedding_seconds, exact_fallback=seed.exact_fallback
    ), neighbors


async def probe(
    keyword: Retriever,
    ctx: WorkspaceContext,
    query: str,
    filters: SearchFilters,
    limit: int,
    steps: list[str],
) -> Found | None:
    identifiers = find_identifiers(query)
    if not identifiers or complex_question(query):
        return None
    steps.append("keyword_probe")
    first = await keyword.search(ctx, query, filters, limit)
    if first.hits and all(i in find_identifiers(first.hits[0].content) for i in identifiers):
        steps.append("exact_identifiers")
        return first
    steps.append("insufficient_identifiers")
    return None
