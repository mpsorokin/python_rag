"""The local benchmark stays usable without a GPU, server, or reference IDs from a database."""

import hashlib
import json
from pathlib import Path

from app.rag.evaluation import load_questions

DATA = Path("datasets/orbita")


def test_orbita_snapshots_and_sources() -> None:
    manifest = [
        json.loads(line) for line in (DATA / "manifest.jsonl").read_text("utf-8").splitlines()
    ]
    assert len(manifest) == len({row["sha256"] for row in manifest}) == 188
    names = {row["file"] for row in manifest}
    assert len(names) == 188
    for stage, count in (("base", 150), ("expansion", 38)):
        files = {row["file"]: row["sha256"] for row in manifest if row["stage"] == stage}
        assert len(files) == count
        assert {
            file.name: hashlib.sha256(file.read_bytes()).hexdigest()
            for file in (DATA / stage).iterdir()
            if file.is_file()
        } == files

    base = load_questions(DATA / "questions-150.jsonl")
    full = load_questions(DATA / "questions.jsonl")
    assert (
        len(base)
        == len(full)
        == len({q.id for q in full})
        == len({q.question for q in full})
        == 200
    )
    assert sum(q.answerable for q in base) == 180
    assert sum(len(q.evidence) == 2 for q in full) == 30
    for q, final in zip(base, full, strict=True):
        assert (q.id, q.question) == (final.id, final.question)
        assert final.answerable and final.expected_answer and final.must_include
        assert final.expected_answer == " ".join(e.quote for e in final.evidence)
        assert {e.document for e in final.evidence} <= names
        if q.answerable:
            assert q == final
            assert all((DATA / "base" / e.document).is_file() for e in q.evidence)
        else:
            assert not q.evidence and not q.expected_answer and not q.must_include
            assert all((DATA / "expansion" / e.document).is_file() for e in final.evidence)

    for size, questions in ((150, base), (188, full), ("188-v2", full)):
        path = DATA / "results" / f"{size}.jsonl"
        rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        for row, item in zip(rows, questions, strict=True):
            assert row["id"] == item.id
            assert row["ranks"].keys() == {"keyword", "vector", "hybrid"}
            assert len(row["supported"]) == len(item.evidence)
            assert all(len(group) == len(item.evidence) for group in row["ranks"].values())
            assert all(s["file"] in names for s in row["sources"])
            assert row["usage"]["input_tokens"] > 0

    withheld = [q.id for q in base if not q.answerable]
    original = {row["file"] for row in manifest if row["stage"] == "base"}
    for version in ("v1", "v2"):
        path = DATA / "results" / f"controls-{version}.jsonl"
        controls = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        assert [r["id"] for r in controls] == withheld
        assert all(set(r["files"]) <= original for r in controls)

    partial = [(q.id, e.document) for q in full if len(q.evidence) == 2 for e in q.evidence]
    for version in ("before-scope", "v2"):
        path = DATA / "results" / f"partial-{version}.jsonl"
        probes = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        assert [(r["id"], r["visible"]) for r in probes] == partial
        assert all(not r["supported"] or r["cited"] for r in probes)
