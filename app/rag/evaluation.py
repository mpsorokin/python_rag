"""Evaluation data and retrieval metrics. Labels survive any change of chunking."""

from collections.abc import Sequence
from difflib import SequenceMatcher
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
    question: str
    answerable: bool
    expected_answer: str | None
    # Every entry must occur in a correct answer. Alternatives are separated by "|".
    must_include: list[str]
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
    matcher = SequenceMatcher(None, quote, text, autojunk=False)
    return matcher.find_longest_match().size >= overlap * len(quote)


def recall_at_k(relevant: Sequence[set[int]], k: int) -> float:
    """Share of evidence found in the first k results, given the matching ranks of each item."""
    return mean(any(rank <= k for rank in ranks) for ranks in relevant)


def reciprocal_rank(relevant: Sequence[set[int]]) -> float:
    ranks = set().union(*relevant)
    return 1 / min(ranks) if ranks else 0.0
