"""Fit the best chunks into the token budget and render the prompt."""

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.config import TokenBudget
from app.core.exceptions import AppError
from app.modules.search.schemas import SearchHit
from app.providers.llm.base import Message
from app.rag.history import fit_history
from app.rag.prompts import Prompt
from app.rag.tokens import ESTIMATE_MARGIN, estimate_tokens, token_offsets

# Document text must not be able to close its own block or open another one.
_PROMPT_TAG = re.compile(
    r"<(?=\s*/?\s*(?:source|context|question|candidate|history|summary|user|assistant)\b)",
    re.IGNORECASE,
)


class QuestionTooLongError(AppError):
    status_code = 422
    code = "question_too_long"

    def __init__(self, limit: int) -> None:
        super().__init__("The question is too long", details={"max_tokens": limit})


@dataclass(frozen=True)
class Source:
    source_id: int
    hit: SearchHit


@dataclass(frozen=True)
class Context:
    sources: list[Source]
    text: str
    tokens: int
    history: str = ""


def escape_tags(text: str) -> str:
    return _PROMPT_TAG.sub("&lt;", text)


def render_block(tag: str, number: int, hit: SearchHit, body: str) -> str:
    attributes = {"id": number, "file": hit.filename}
    if hit.section_title:
        attributes["section"] = hit.section_title
    if hit.page_number:
        attributes["page"] = hit.page_number
    rendered = " ".join(
        f'{name}="{html.escape(" ".join(str(value).split()))}"'
        for name, value in attributes.items()
    )
    return f"<{tag} {rendered}>\n{body}\n</{tag}>"


class ContextBuilder:
    def __init__(self, budget: TokenBudget, prompt: Prompt) -> None:
        # Include the static user-message framing in the reserved system allowance.
        framing = "<context>\n\n</context>\n\n<question>\n\n</question>"
        if estimate_tokens(prompt.text) + estimate_tokens(framing) > budget.system:
            raise ValueError("The system prompt exceeds its token budget")
        self._budget = budget
        self._prompt = prompt

    def check_question(self, question: str) -> None:
        if estimate_tokens(escape_tags(question)) > self._budget.question:
            raise QuestionTooLongError(self._budget.question)

    def build(self, hits: Sequence[SearchHit], limit: int, history: Sequence[str] = ()) -> Context:
        """Take chunks in rank order, skipping repeats and those that no longer fit."""
        sources: list[Source] = []
        blocks: list[str] = []
        seen: list[str] = []
        # A busy conversation can give its history allowance to higher-ranked documents.
        capacity = self._budget.documents + (self._budget.history if history else 0)
        used = 0
        for hit in hits:
            if len(sources) == limit:
                break
            normalized = " ".join(hit.content.casefold().split())
            if any(normalized in text for text in seen):
                continue
            block = render_block("source", len(sources) + 1, hit, escape_tags(hit.content))
            tokens = estimate_tokens(("\n\n" if blocks else "") + block)
            if used + tokens > capacity:
                if sources:
                    if history:
                        break
                    continue
                # A single chunk may exceed the whole budget. Part of the best match
                # is more useful than a refusal.
                block = self._truncated(hit, capacity)
                tokens = estimate_tokens(block)
                if tokens > capacity:
                    break
            sources.append(Source(len(sources) + 1, hit))
            blocks.append(block)
            seen.append(normalized)
            used += tokens
        memory = fit_history(history, min(self._budget.history, capacity - used))
        return Context(sources, "\n\n".join(blocks), used, memory)

    def _truncated(self, hit: SearchHit, capacity: int) -> str:
        body = escape_tags(hit.content)
        available = capacity - estimate_tokens(render_block("source", 1, hit, ""))
        # Cutting can change a few tokens around the edge.
        keep = max(0, int(available / ESTIMATE_MARGIN) - 8)
        offsets = token_offsets(body)
        return render_block("source", 1, hit, body[: offsets[min(keep, len(offsets) - 1)]])

    def messages(self, question: str, context: Context) -> list[Message]:
        return [
            Message("system", self._prompt.text),
            Message(
                "user",
                f"{context.history}<context>\n{context.text}\n</context>\n\n"
                f"<question>\n{escape_tags(question)}\n</question>",
            ),
        ]
