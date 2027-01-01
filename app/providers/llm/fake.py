"""An offline stand-in that follows the answer prompt's contract."""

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
_QUESTION = re.compile(r"<question>\n(.*?)\n</question>", re.DOTALL)


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"\w+", text.casefold()) if len(word) > 3}


class FakeLLMProvider(ModelAdapter):
    """Quote the sentence sharing the most words with the question, or refuse."""

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        prompt = messages[-1].content
        question = _QUESTION.search(prompt)
        wanted = _words(question[1] if question else prompt)
        candidates = [
            (len(wanted & _words(sentence)), sentence.strip(), source_id)
            for source_id, body in _SOURCE.findall(prompt)
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", body)
        ]
        score, sentence, source_id = max(candidates, key=lambda item: item[0], default=(0, "", ""))
        text = f"{sentence} [{source_id}]" if score else "INSUFFICIENT_CONTEXT"
        yield TextDelta(text)
        usage = TokenUsage(sum(count_tokens(item.content) for item in messages), count_tokens(text))
        yield self._end(usage, StopReason.END)
