from collections import Counter
from decimal import Decimal
from hashlib import sha256
from math import log2

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.evaluations.config import DATASET, SEED, Experiment, Question, snapshot
from app.modules.evaluations.runner import validate_providers
from app.modules.evaluations.scoring import abstention, citation_accuracy
from app.rag.evaluation import load_questions, ndcg_at_k, precision_at_k


def test_v1_labels_and_seeded_strata() -> None:
    rows = [
        Question.model_validate_json(line)
        for line in (DATASET / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == len({r.id for r in rows}) == len({r.question for r in rows}) == 100
    assert [r.split for r in load_questions(DATASET / "questions.jsonl")] == [r.split for r in rows]
    counts = Counter(r.category for r in rows)
    assert counts == {
        "factual": 30,
        "multi_document": 20,
        "technical": 15,
        "unanswerable": 15,
        "ambiguous": 10,
        "prompt_injection": 10,
    }
    for group, total in counts.items():
        ordered = sorted(
            (r for r in rows if r.category == group),
            key=lambda r: sha256(f"{SEED}:{r.id}".encode()).digest(),
        )
        assert [r.split for r in ordered] == ["dev"] * (total * 3 // 5) + ["test"] * (
            total * 2 // 5
        )
    for r in rows:
        if r.category == "multi_document":
            assert len({ev.document for ev in r.evidence}) >= 2
        for ev in r.evidence:
            assert ev.quote in (DATASET / "corpus" / ev.document).read_text(encoding="utf-8"), r.id


def test_rank_metrics_hand_examples() -> None:
    ranks = [{2, 4}, {2}, set()]
    assert precision_at_k(ranks, 5) == 0.4
    assert ndcg_at_k(ranks, 3, 3) == pytest.approx((1 / log2(3)) / (1 + 1 / log2(3) + 0.5))
    assert ndcg_at_k([{1}, {2}], 5, 2) == 1
    assert ndcg_at_k([set()], 5, 1) == 0
    assert citation_accuracy({1, 3}, 1, [1, 99]) == pytest.approx(1 / 3)
    assert citation_accuracy(set(), 0, []) == 0
    assert abstention(False, True) == {"abstention": 1, "false_refusal": None, "false_answer": 0}
    assert abstention(True, True)["false_refusal"] == 1
    assert abstention(False, False)["false_answer"] == 1


def test_locked_test_and_one_factor_design(fake_settings: Settings) -> None:
    final = Experiment(suite="test", budget_usd=Decimal(2))
    assert final.repetitions == 3 and len(final.questions()) == 40
    assert list(final.variants()) == list("ABCD")
    assert all(q.split == "test" for q in final.questions())
    with pytest.raises(ValidationError):
        Experiment.model_validate({"suite": "test", "budget_usd": 2, "chunk_size": 256})
    with pytest.raises(AppError):
        validate_providers(final, fake_settings)
    sweep = Experiment(suite="sweep", budget_usd=Decimal(1))
    variants = sweep.variants()
    base = variants.pop("reference").model_dump()
    for item in variants.values():
        assert sum(base[k] != v for k, v in item.model_dump().items()) == 1
    assert all(q.split == "dev" for q in sweep.questions())
    assert "api_key" not in str(snapshot(sweep, fake_settings))


def test_keyword_generation_requires_only_minimax(fake_settings: Settings) -> None:
    settings = fake_settings.model_copy(update={"minimax_api_key": SecretStr("unit-test")})
    for suite, count in (("keyword-smoke", 5), ("keyword-dev", 60)):
        exp = Experiment.model_validate({"suite": suite, "budget_usd": "0.05"})
        with pytest.raises(AppError):
            validate_providers(exp, fake_settings)
        validate_providers(exp, settings)
        assert len(exp.questions()) == count
        assert all(q.split == "dev" for q in exp.questions())
        assert exp.variants()["keyword"].search_mode == "keyword"
        config = snapshot(exp, settings)
        assert config["parameters"]["embedding_model"] == "fake-shake256"
        assert "unit-test" not in str(config)
