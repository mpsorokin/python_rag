"""Compare answer models on the mini dataset: time to first token, correctness and cost.

Every question gets the passage with its evidence and distractors, so retrieval does not
influence the result. Questions go to the configured provider and are billed.
"""

import argparse
import asyncio
import random
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

from app.core.config import Effort, Settings, get_settings
from app.modules.search.schemas import SearchHit
from app.providers.llm.base import GenerationOptions, LLMProvider, StreamEnd
from app.providers.llm.errors import LLMError, LLMRateLimitError
from app.providers.llm.factory import create_provider
from app.rag.chunking.structure import StructureChunker
from app.rag.citations import check_citations, split_refusal
from app.rag.context import ContextBuilder
from app.rag.evaluation import EvalQuestion, load_questions, supports
from app.rag.loaders.base import DocumentFormat
from app.rag.loaders.registry import LOADERS
from app.rag.normalization import normalize_blocks
from app.rag.pipeline import ANSWER_PROMPT
from app.rag.prompts import load_prompt

DATASET = Path("datasets/eval/mini")
CONTEXT_CHUNKS = 5
RATE_LIMIT_RETRIES = 6
RATE_LIMIT_PAUSE = 30.0
# Effort settings for explicitly requested comparisons.
MODELS: tuple[tuple[str, Effort], ...] = (
    ("MiniMax-M4", "low"),
    ("MiniMax-M3.1-Flash", "medium"),
    ("DeepSeek-Flash", "none"),
    ("MiniMax-M3", "none"),
)


class Pacer:
    """Space out requests of all models, because they share the limit of one key."""

    def __init__(self, per_minute: float) -> None:
        self._interval = 60 / per_minute
        self._next = 0.0

    async def wait(self) -> None:
        now = perf_counter()
        slot = max(now, self._next)
        self._next = slot + self._interval
        await asyncio.sleep(slot - now)

    def pause(self, seconds: float) -> None:
        self._next = max(self._next, perf_counter() + seconds)


@dataclass(frozen=True)
class Answer:
    question: EvalQuestion
    text: str
    passed: bool
    invalid_citations: int
    ttft: float
    total: float
    cost: Decimal


def load_chunks() -> list[SearchHit]:
    chunker = StructureChunker(512, 64)
    return [
        SearchHit(
            chunk_id=uuid4(),
            document_id=uuid4(),
            filename=path.name,
            chunk_index=index,
            content=chunk.content,
            token_count=chunk.token_count,
            page_number=None,
            section_title=chunk.section_title,
            metadata={},
            score=0,
            rank=1,
        )
        for path in sorted((DATASET / "corpus").glob("*.md"))
        for index, chunk in enumerate(
            chunker.split(normalize_blocks(LOADERS[DocumentFormat.MARKDOWN](path.read_bytes())))
        )
    ]


def select_context(question: EvalQuestion, chunks: list[SearchHit]) -> list[SearchHit]:
    """Evidence first, then neighbors from the same document, which are the hardest to ignore."""
    rng = random.Random(question.id)  # noqa: S311 - reproducible sampling
    gold = [
        hit
        for hit in chunks
        if any(supports(item, hit.filename, hit.content) for item in question.evidence)
    ]
    documents = {hit.filename for hit in gold}
    others = [hit for hit in chunks if hit not in gold]
    rng.shuffle(others)
    others.sort(key=lambda hit: hit.filename not in documents)
    selected = (gold + others)[:CONTEXT_CHUNKS]
    rng.shuffle(selected)
    return selected


def is_russian(text: str) -> bool:
    """By the prevailing script, because Russian answers quote English names."""
    cyrillic = len(re.findall(r"[а-яё]", text, re.IGNORECASE))
    return cyrillic > len(re.findall(r"[a-z]", text, re.IGNORECASE))


def is_correct(question: EvalQuestion, text: str, refused: bool, cited: list[SearchHit]) -> bool:
    # An empty refusal is replaced by a fixed sentence, so it has no language of its own.
    if text and is_russian(text) != is_russian(question.question):
        return False
    if not question.answerable:
        return refused
    # Numbers may be written as 1500, 1,500 or 1 500.
    plain = re.sub(r"(?<=\d)[,\s\u00a0\u202f](?=\d{3}\b)", "", text.casefold())
    return (
        not refused
        and all(re.search(item.casefold(), plain) for item in question.must_include)
        and any(
            supports(item, hit.filename, hit.content) for item in question.evidence for hit in cited
        )
    )


async def answer(
    provider: LLMProvider,
    effort: Effort,
    question: EvalQuestion,
    chunks: list[SearchHit],
    settings: Settings,
) -> Answer:
    budget = settings.token_budget
    builder = ContextBuilder(budget, load_prompt(ANSWER_PROMPT))
    context = builder.build(select_context(question, chunks), CONTEXT_CHUNKS)
    options = GenerationOptions(
        effort=effort,
        answer_tokens=budget.answer,
        reasoning_tokens=budget.reasoning,
        temperature=0.1,
    )
    text, ttft, cost = "", 0.0, Decimal(0)
    start = perf_counter()
    async with asyncio.timeout(settings.llm_timeout_seconds):
        async for event in provider.stream(builder.messages(question.question, context), options):
            if isinstance(event, StreamEnd):
                cost = event.cost_usd
            else:
                ttft = ttft or perf_counter() - start
                text += event.text
    total = perf_counter() - start
    refused, visible = split_refusal(text)
    checked = check_citations(visible, {source.source_id for source in context.sources})
    cited = [source.hit for source in context.sources if source.source_id in checked.cited]
    passed = is_correct(question, checked.text, refused, cited)
    return Answer(question, text, passed, checked.invalid, ttft, total, cost)


async def measure(
    name: str,
    effort: Effort,
    questions: list[EvalQuestion],
    chunks: list[SearchHit],
    pacer: Pacer,
) -> str:
    settings = get_settings()
    provider = create_provider(settings, name)
    if provider is None:
        return f"| {name} | no API key |"

    async def ask(question: EvalQuestion) -> Answer:
        for _ in range(RATE_LIMIT_RETRIES):
            await pacer.wait()
            try:
                return await answer(provider, effort, question, chunks, settings)
            except LLMRateLimitError:
                print(f"[{name}] {question.id} rate limited, pausing", flush=True)
                pacer.pause(RATE_LIMIT_PAUSE)
        raise LLMRateLimitError

    answers: list[Answer] = []
    errors: list[str] = []
    try:
        # One request at a time per model, so that requests do not queue behind each other.
        for question in questions:
            try:
                answers.append(await ask(question))
            except (LLMError, TimeoutError) as exc:
                errors.append(f"{question.id} {type(exc).__name__}")
    finally:
        await provider.aclose()
    for item in answers:
        if not item.passed:
            print(f"[{name}] {item.question.id} {item.question.question}\n    {item.text!r}")
    if errors:
        print(f"[{name}] errors: {', '.join(errors)}")
    if not answers:
        return f"| {name} | 0/{len(questions)} | | | | |"
    ttft = sorted(item.ttft for item in answers)
    return (
        f"| {name}, effort={effort} | {sum(item.passed for item in answers)}/{len(questions)} "
        f"| {sum(item.invalid_citations for item in answers)} "
        f"| {median(ttft):.2f} / {ttft[-1]:.2f} "
        f"| {median(item.total for item in answers):.2f} "
        f"| {sum(item.cost for item in answers) / len(answers) * 1000:.3f} |"
    )


def selected_models(names: list[str], settings: Settings) -> list[tuple[str, Effort]]:
    if not names:
        return [(settings.llm_answer_model, settings.llm_answer_effort)]
    return [(name, effort) for name, effort in MODELS if name in names]


async def run(names: list[str], per_minute: float) -> None:
    pacer = Pacer(per_minute)
    questions = load_questions(DATASET / "questions.jsonl")
    chunks = await asyncio.to_thread(load_chunks)
    rows = await asyncio.gather(
        *(
            measure(name, effort, questions, chunks, pacer)
            for name, effort in selected_models(names, get_settings())
        )
    )
    print(
        "\n| Model | Correct | Invalid citations | TTFT median / max, s | Total median, s "
        "| USD per 1,000 answers |\n|---|---:|---:|---:|---:|---:|"
    )
    print("\n".join(rows))


if __name__ == "__main__":
    known = [name for name, _ in MODELS]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="*", help="Models to compare (default: LLM_ANSWER_MODEL)")
    parser.add_argument(
        "--rpm", type=float, default=150, help="Requests per minute. An M Plan key needs about 20"
    )
    args = parser.parse_args()
    if unknown := set(args.models) - set(known):
        parser.error(f"unknown models: {', '.join(sorted(unknown))}")
    asyncio.run(run(args.models, args.rpm))
