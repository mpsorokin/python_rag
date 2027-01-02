from pathlib import Path

import pytest

from app.rag.evaluation import (
    Evidence,
    load_questions,
    recall_at_k,
    reciprocal_rank,
    supports,
)

DATASET = Path("datasets/eval/mini")


def test_every_quote_exists_in_the_corpus() -> None:
    questions = load_questions(DATASET / "questions.jsonl")
    assert len({item.id for item in questions}) == 30
    for item in questions:
        assert item.answerable == bool(item.evidence) == bool(item.must_include)
        for evidence in item.evidence:
            text = (DATASET / "corpus" / evidence.document).read_text(encoding="utf-8")
            assert evidence.quote in text, item.id


def test_relevance_by_quote() -> None:
    evidence = Evidence(document="a.md", quote="Access token TTL is 15 minutes.")
    assert supports(evidence, "a.md", "Intro. access token\nTTL is 15 minutes. More")
    assert supports(evidence, "a.md", "token TTL is 15 minutes.")
    assert not supports(evidence, "a.md", "Access token TTL")
    assert not supports(evidence, "b.md", evidence.quote)


def test_retrieval_metrics() -> None:
    # Two pieces of evidence: one at ranks 2 and 4, another at rank 6.
    found = [{2, 4}, {6}]
    assert recall_at_k(found, 5) == 0.5
    assert recall_at_k(found, 6) == 1
    assert reciprocal_rank(found) == 0.5
    assert recall_at_k([set()], 5) == reciprocal_rank([set()]) == 0
    assert reciprocal_rank([{3}]) == pytest.approx(1 / 3)
