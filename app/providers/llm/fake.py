"""An offline stand-in that follows the contracts of the prompts."""

import json
import re
from collections.abc import AsyncGenerator, Sequence

from app.providers.llm.adapters import ModelAdapter
from app.providers.llm.base import (
    GenerationOptions,
    Message,
    StopReason,
    StreamEvent,
    TextDelta,
    TokenUsage,
)
from app.rag.tokens import count_tokens

_SOURCE = re.compile(r'<source id="(\d+)"[^>]*>\n(.*?)\n</source>', re.DOTALL)
_CANDIDATE = re.compile(r'<candidate id="(\d+)"[^>]*>\n(.*?)\n</candidate>', re.DOTALL)
_QUESTION = re.compile(r"<question>\n(.*?)\n</question>", re.DOTALL)


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"\w+", text.casefold()) if len(word) > 3}


class FakeLLMProvider(ModelAdapter):
    """Judge relevance by the number of words shared with the question."""

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        prompt = next(item.content for item in reversed(messages) if item.role == "user")
        match = _QUESTION.search(prompt)
        question = match[1] if match else prompt
        if candidates := _CANDIDATE.findall(prompt):
            text = self._rank(question, candidates)
        elif options.json_object:
            text = json.dumps({"query": question}, ensure_ascii=False)
        else:
            text = self._answer(question, prompt)
        yield TextDelta(text)
        usage = TokenUsage(sum(count_tokens(item.content) for item in messages), count_tokens(text))
        yield self._end(usage, StopReason.END)

    @staticmethod
    def _rank(question: str, candidates: list[tuple[str, str]]) -> str:
        wanted = _words(question)
        scores = {int(number): len(wanted & _words(body)) for number, body in candidates}
        relevant = [number for number, score in scores.items() if score]
        return json.dumps({"ranking": sorted(relevant, key=lambda number: -scores[number])})

    @staticmethod
    def _answer(question: str, prompt: str) -> str:
        """Quote the best matching sentence, or refuse."""
        wanted = _words(question)
        candidates = [
            (len(wanted & _words(sentence)), sentence.strip(), source_id)
            for source_id, body in _SOURCE.findall(prompt)
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", body)
        ]
        score, sentence, source_id = max(candidates, key=lambda item: item[0], default=(0, "", ""))
        return f"{sentence} [{source_id}]" if score else "INSUFFICIENT_CONTEXT"
