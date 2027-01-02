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
_PREVIOUS = re.compile(r"<user>(.*?)</user>", re.DOTALL)
_PRONOUN = re.compile(r"\b(it|they|this|that|он|она|оно|они|его|её|их)\b", re.I)


def _words(text: str) -> set[str]:
    return {
        word.casefold()
        for word in re.findall(r"\w+", text)
        if len(word) > 3 or (len(word) >= 2 and word.isupper())
    }


class FakeLLMProvider(ModelAdapter):
    """Judge relevance by the number of words shared with the question."""

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        prompt = next(item.content for item in reversed(messages) if item.role == "user")
        match = _QUESTION.search(prompt)
        question = match[1] if match else prompt
        previous = _PREVIOUS.findall(prompt)
        if previous and match and _PRONOUN.search(question):
            subject = re.findall(r"\b[A-Z]{2,}\b", previous[-1])
            replacement = subject[-1] if subject else previous[-1][:500]
            question = _PRONOUN.sub(lambda _: replacement, question, count=1)
        if not match and prompt.startswith(("<summary>", "<user>", "<assistant>")):
            text = re.sub(r"</?(?:user|assistant|summary)>", "", prompt)[:500]
        elif options.json_object and messages[0].content.startswith("Plan a bilingual"):
            text = json.dumps(
                {
                    "alternatives": [question, question.lower()],
                    "parts": [question],
                    "hypothesis": question[:2000],
                }
            )
        elif options.json_object and messages[0].content.startswith("Evaluate a RAG answer."):
            # Exercise the judge contract offline. Only support verbatim extracts.
            payload = json.loads(prompt)
            claim = re.sub(r"\[\d+\]", "", payload["answer"]).strip()
            supported = [
                int(number)
                for number, body in _SOURCE.findall(payload["context"])
                if int(number) in payload["cited"] and claim and claim in body
            ]
            text = json.dumps(
                {
                    "faithful": bool(supported),
                    "relevant": bool(_words(claim) & _words(payload["question"])),
                    "supported_ids": supported,
                }
            )
        elif candidates := _CANDIDATE.findall(prompt):
            text = self._rank(question, candidates)
        elif options.json_object:
            question = re.sub(r"(?<=[A-Z])-(?=[а-яё])", " ", question)
            text = json.dumps({"query": question}, ensure_ascii=False)
        else:
            text = self._answer(question, prompt)
        for offset in range(0, len(text), 12):
            yield TextDelta(text[offset : offset + 12])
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
