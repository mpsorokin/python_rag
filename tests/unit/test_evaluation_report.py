import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from app.modules.evaluations.config import Experiment
from app.modules.evaluations.router import Report, Result
from scripts.evaluation_report import (
    agreement,
    archive,
    bootstrap,
    by_question,
    compare,
    export_review,
    main,
    paired,
    summary,
)


def test_paired_comparison_uses_questions_as_units() -> None:
    row = Result(
        variant="D",
        question_id="q01",
        category="factual",
        repetition=1,
        metrics={"recall5": 1},
        details={},
    )
    repeat = row.model_copy(update={"repetition": 2, "metrics": {"recall5": 0}})
    missing = row.model_copy(update={"question_id": "q02", "metrics": {"recall5": None}})
    points = by_question([row, repeat, missing], "recall5")
    assert points == {"q01": 0.5}
    assert paired({"q01": 0.25, "q03": 1}, points) == [0.25]
    assert bootstrap([0.25]) == (0.25, 0.25)


def test_report_compares_each_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = tmp_path / "comparison.md"
    for effort in ("low", "medium", "high"):
        run = Report(
            id=uuid4(),
            workspace_id=uuid4(),
            status="completed",
            error=None,
            configuration={
                "experiment": {"suite": "keyword-dev"},
                "variants": {"keyword": {}},
                "questions": ["q01"],
                "repetitions": 1,
                "dataset_sha256": "test",
                "code_sha256": "test",
                "parameters": {"llm_answer_model": "model", "llm_answer_effort": effort},
            },
            dataset_version="v1",
            commit="test",
            spent_usd=Decimal(0),
            reserved_usd=Decimal(0),
            created_at=datetime.now(UTC),
            results=[
                Result(
                    variant="keyword",
                    question_id="q01",
                    category="factual",
                    repetition=1,
                    metrics={"relevance": float(effort != "low")},
                    details={"answer": "yes"},
                )
            ],
        )
        (tmp_path / f"{effort}.json").write_text(run.model_dump_json(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "report",
            "high.json",
            "--baseline",
            "low.json",
            "--baseline",
            "medium.json",
            "--output",
            str(output),
        ],
    )
    main()
    text = output.read_text(encoding="utf-8")
    low, medium = text.split("## Paired changes from model (medium effort)")
    assert "## Paired changes from model (low effort)" in low
    assert "| keyword | relevance | 1 | 1.0000 |" in low
    assert "| keyword | relevance | 1 | 0.0000 |" in medium


def test_blinded_human_review_and_agreement(tmp_path: Path) -> None:
    exp = Experiment(suite="dev", budget_usd=Decimal("1"))
    verdict = {"faithful": True, "relevant": True, "supported_ids": [1]}
    report = Report(
        id=uuid4(),
        workspace_id=uuid4(),
        status="completed",
        error=None,
        configuration={
            "experiment": exp.model_dump(mode="json"),
            "variants": {"D": {}, "A": {}},
            "questions": [q.id for q in exp.questions() if q.answerable],
            "repetitions": 1,
            "dataset_sha256": "test",
            "code_sha256": "test",
            "parameters": {},
        },
        dataset_version="v1",
        commit="test",
        spent_usd=Decimal(0),
        reserved_usd=Decimal(0),
        created_at=datetime.now(UTC),
        results=[
            Result(
                variant=v,
                question_id=q.id,
                category=q.category,
                repetition=1,
                metrics={"relevance": 1},
                details={"answer": "yes [1]", "context": "yes", "cited": [1], "verdict": verdict},
            )
            for q in exp.questions()
            if q.answerable
            for v in ("D", "A")
        ],
    )
    assert "Difference vs A" in summary(report)
    archived = archive(report, summary(report), tmp_path)
    assert archived.parent.name == report.created_at.date().isoformat()
    assert json.loads(archived.with_suffix(".json").read_bytes()) == report.configuration
    assert "yes [1]" not in archived.read_text(encoding="utf-8")
    assert "| A | relevance | 47 | 0.0000 |" in compare(report, report)
    other = report.model_copy(deep=True)
    other.configuration["dataset_sha256"] = "different"
    with pytest.raises(ValueError, match="dataset_sha256"):
        compare(other, report)
    path = tmp_path / "review.jsonl"
    export_review(report, path)
    labels = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(labels) == 20
    assert all("verdict" not in label and label["human"]["faithful"] is None for label in labels)
    for label in labels:
        label["human"] = verdict.copy()
    labels[0]["human"]["relevant"] = False
    assert "19/20 (95%)" in agreement(report, labels)
    with pytest.raises(ValueError):
        agreement(report, labels[:-1])
