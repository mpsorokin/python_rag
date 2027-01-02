"""Turn a question into a search query. The answer is still written for the question."""

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError

from app.core.config import Effort
from app.providers.llm.base import GenerationOptions, Message
from app.providers.llm.errors import LLMInvalidJSONError
from app.rag.context import escape_tags
from app.rag.expansion import Plan, messages
from app.rag.generation import LLMService
from app.rag.identifiers import find_identifiers
from app.rag.prompts import load_prompt

REWRITE_PROMPT = "rewrite-v1"
CONTEXTUAL_PROMPT = "contextual-v1"


class QueryTransformer(Protocol):
    async def expand(self, workspace_id: UUID, question: str) -> list[str]: ...

    async def transform(self, workspace_id: UUID, question: str, history: str = "") -> str: ...


class _Rewritten(BaseModel):
    query: str = Field(min_length=1, max_length=2_000)


class LLMQueryRewriter(QueryTransformer):
    def __init__(self, llm: LLMService, effort: Effort) -> None:
        self._llm = llm
        self._prompt = load_prompt(REWRITE_PROMPT)
        self._options = GenerationOptions(
            effort=effort, answer_tokens=500, reasoning_tokens=1_000, json_object=True
        )

    async def expand(self, workspace_id: UUID, question: str) -> list[str]:
        result = await self._llm.generate(
            workspace_id,
            "rewrite",
            messages(question),
            GenerationOptions(self._options.effort, 512, 2048, json_object=True),
            prompt_version="multi-v1",
        )
        try:
            return Plan.model_validate_json(result.text).alternatives
        except ValidationError as exc:
            raise LLMInvalidJSONError from exc

    async def transform(self, workspace_id: UUID, question: str, history: str = "") -> str:
        system, version = self._prompt.text, self._prompt.version
        if history:
            for name in ("history-v1", CONTEXTUAL_PROMPT):
                system += "\n" + load_prompt(name).text
                version += "+" + name
        result = await self._llm.generate_json(
            _Rewritten,
            workspace_id,
            "rewrite",
            [
                Message("system", system),
                Message("user", f"{history}<question>\n{escape_tags(question)}\n</question>"),
            ],
            self._options,
            prompt_version=version,
        )
        return keep_identifiers(question, " ".join(result.query.split()))


def keep_identifiers(question: str, query: str) -> str:
    """Restore names and codes that the model dropped or changed."""
    missing = [name for name in find_identifiers(question) if name not in query]
    return " ".join([query, *missing])
