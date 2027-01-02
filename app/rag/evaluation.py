"""Evaluation data and retrieval metrics. Labels survive any change of chunking."""

from collections.abc import Sequence
from difflib import SequenceMatcher
from math import log2
from pathlib import Path
from statistics import mean

from pydantic import BaseModel, ConfigDict, Field


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document: str
    quote: str = Field(min_length=1)


class EvalQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    split: str | None = None
    category: str | None = None
    question: str
    answerable: bool
    expected_answer: str | None
    # Every entry must occur in a correct answer. Alternatives are separated by "|".
    must_include: list[str] = Field(default_factory=list)
    evidence: list[Evidence]


def load_questions(path: Path) -> list[EvalQuestion]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [EvalQuestion.model_validate_json(line) for line in lines if line.strip()]


def supports(evidence: Evidence, document: str, content: str, *, overlap: float = 0.6) -> bool:
    """A chunk counts if it holds most of the quote in one piece, so a split quote still works."""
    if document != evidence.document:
        return False
    quote = " ".join(evidence.quote.casefold().split())
    text = " ".join(content.casefold().split())
    if quote in text:
        return True
    matcher = SequenceMatcher(None, quote, text, autojunk=False)
    return matcher.find_longest_match().size >= overlap * len(quote)


def recall_at_k(relevant: Sequence[set[int]], k: int) -> float:
    """Share of evidence found in the first k results, given the matching ranks of each item."""
    return mean(any(rank <= k for rank in ranks) for ranks in relevant)


def reciprocal_rank(relevant: Sequence[set[int]]) -> float:
    ranks = set().union(*relevant)
    return 1 / min(ranks) if ranks else 0.0


def precision_at_k(relevant: Sequence[set[int]], k: int) -> float:
    """Count each retrieved chunk once, even when it covers several quotes."""
    return len({r for ranks in relevant for r in ranks if r <= k}) / k


def ndcg_at_k(relevant: Sequence[set[int]], k: int, total_relevant: int) -> float:
    """Binary chunk gains. The ideal order includes matches missing from retrieval."""
    ideal = sum(1 / log2(r + 1) for r in range(1, min(k, total_relevant) + 1))
    ranks = {r for group in relevant for r in group if r <= k}
    return sum(1 / log2(r + 1) for r in ranks) / ideal if ideal else 0.0
