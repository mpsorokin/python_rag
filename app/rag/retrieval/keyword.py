"""Keyword search with PostgreSQL full-text search.

Ranks come from ts_rank. Unlike BM25, it does not know how rare a word is in the corpus.
"""

import re
from collections.abc import Sequence

from sqlalchemy import ColumnElement, RowMapping, Text, cast, func
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.documents.models import Document, DocumentChunk
from app.modules.search.schemas import SearchFilters
from app.modules.workspaces.dependencies import WorkspaceContext
from app.rag.identifiers import find_identifiers
from app.rag.retrieval.base import Found, Retriever, eligible_chunks, to_found

# Ranking cost grows with the number of query words. Questions are far shorter than this.
_MAX_WORDS = 100
# A dash between words is punctuation, but websearch_to_tsquery reads it as NOT.
_DASH = re.compile(r"(?<!\S)-+(?!\S)")
_OPERATORS = re.compile(r'(?<!\S)-+|"')


def _parse(configuration: str, query: str) -> ColumnElement[str]:
    return func.websearch_to_tsquery(cast(configuration, REGCONFIG), query, type_=TSQUERY)


def _strict(query: str) -> ColumnElement[str]:
    """All words in any form, or all words exactly as written."""
    either = _parse("russian", query).op("||", return_type=TSQUERY())
    return either(_parse("simple", query))


def _relaxed(query: str) -> ColumnElement[str]:
    """Any word. Parts of one identifier such as ORB-4290 must still stand together.

    Exact identifiers count twice. Other words skip "simple", because it keeps stop words.
    """
    plain = _OPERATORS.sub(" ", query)
    words = cast(func.replace(cast(_parse("russian", plain), Text), " & ", " | "), TSQUERY)
    identifiers = _parse("simple", " or ".join(find_identifiers(plain)))
    return words.op("||", return_type=TSQUERY())(identifiers)


class KeywordRetriever(Retriever):
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def search(
        self, ctx: WorkspaceContext, query: str, filters: SearchFilters, limit: int
    ) -> Found:
        # PostgreSQL text cannot contain NUL characters.
        words = _DASH.sub(" ", query.replace("\x00", " ")).split()[:_MAX_WORDS]
        query = " ".join(words)
        async with self._sessions() as session:
            rows = await self._matching(session, ctx, _strict(query), filters, limit)
            if not rows:
                # A long question rarely has all of its words in one chunk.
                rows = await self._matching(session, ctx, _relaxed(query), filters, limit)
        return to_found(rows, "keyword")

    async def _matching(
        self,
        session: AsyncSession,
        ctx: WorkspaceContext,
        tsquery: ColumnElement[str],
        filters: SearchFilters,
        limit: int,
    ) -> Sequence[RowMapping]:
        chunk = DocumentChunk
        score = func.ts_rank(chunk.search_vector, tsquery)
        result = await session.execute(
            eligible_chunks(ctx, filters, score)
            .where(chunk.search_vector.op("@@")(tsquery))
            # Equal scores are common. Random IDs would reorder them after every reindexing.
            .order_by(score.desc(), Document.filename, chunk.chunk_index, chunk.id)
            .limit(limit)
        )
        return result.mappings().all()
