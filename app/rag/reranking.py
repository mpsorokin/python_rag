"""Order search candidates by their relevance to the question."""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel

from app.core.config import Effort
from app.modules.search.schemas import SearchHit
from app.providers.llm.base import GenerationOptions, Message
from app.rag.context import escape_tags, render_block
from app.rag.generation import LLMService
from app.rag.prompts import load_prompt

RERANK_PROMPT = "rerank-v1"
MAX_CANDIDATES = 30
# A default chunk of 512 tokens fits. Longer ones are judged by their beginning.
_MAX_CHARACTERS = 4_000


class Reranker(Protocol):
    async def rank(
        self, workspace_id: UUID, question: str, hits: Sequence[SearchHit]
    ) -> list[UUID]:
        """Return chunk IDs, most relevant first. The caller checks the list."""
        ...


class NoopReranker(Reranker):
    async def rank(
        self, workspace_id: UUID, question: str, hits: Sequence[SearchHit]
    ) -> list[UUID]:
        return [hit.chunk_id for hit in hits]


class _Ranking(BaseModel):
    ranking: list[int]


class LLMReranker(Reranker):
    """Show all candidates to the model in one request and ask for their order."""

    def __init__(self, llm: LLMService, effort: Effort) -> None:
        self._llm = llm
        self._prompt = load_prompt(RERANK_PROMPT)
        self._options = GenerationOptions(
            effort=effort, answer_tokens=500, reasoning_tokens=2_000, json_object=True
        )

    async def rank(
        self, workspace_id: UUID, question: str, hits: Sequence[SearchHit]
    ) -> list[UUID]:
        # Short numbers cost fewer tokens than UUIDs and cannot point outside the list.
        candidates = "\n\n".join(
            render_block("candidate", number, hit, escape_tags(hit.content[:_MAX_CHARACTERS]))
            for number, hit in enumerate(hits, 1)
        )
        result = await self._llm.generate_json(
            _Ranking,
            workspace_id,
            "rerank",
            [
                Message("system", self._prompt.text),
                Message(
                    "user",
                    f"{candidates}\n\n<question>\n{escape_tags(question)}\n</question>",
                ),
            ],
            self._options,
            prompt_version=self._prompt.version,
        )
        return [hits[n - 1].chunk_id for n in result.ranking if 1 <= n <= len(hits)]


def reorder(hits: Sequence[SearchHit], order: Sequence[UUID]) -> list[SearchHit]:
    """Ignore unknown and repeated IDs. Keep omitted hits in their previous order."""
    remaining = {hit.chunk_id: hit for hit in hits}
    ranked = [remaining.pop(chunk_id) for chunk_id in order if chunk_id in remaining]
    return [
        hit.model_copy(
            update={"rank": rank, "ranks": hit.ranks.model_copy(update={"reranked": rank})}
        )
        for rank, hit in enumerate([*ranked, *remaining.values()], 1)
    ]
