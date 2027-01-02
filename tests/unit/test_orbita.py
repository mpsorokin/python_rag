"""The local benchmark stays usable without a GPU, server, or reference IDs from a database."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from app.rag.evaluation import load_questions

DATA = Path("datasets/orbita")


def test_orbita_advanced_markdown() -> None:
    docs = DATA / "advanced"
    manifest = [
        json.loads(line)
        for line in (DATA / "advanced-manifest.jsonl").read_text("utf-8").splitlines()
    ]
    original = [
        json.loads(line) for line in (DATA / "manifest.jsonl").read_text("utf-8").splitlines()
    ]
    assert len(manifest) == 800
    for key in ("id", "file", "sha256"):
        assert len({r[key] for r in original + manifest}) == 988
    assert {p.name for p in docs.iterdir()} == {r["file"] for r in manifest}
    assert sorted(Counter(r["area"] for r in manifest).values()) == [80] * 10
    assert sorted(Counter(r["series"] for r in manifest).values()) == [8] * 100
    pairs = {(r["series"], r["kind"]) for r in manifest}
    assert len(pairs) == 800 and len({r["kind"] for r in manifest}) == 8
    paths = {r["id"]: DATA / r["stage"] / r["file"] for r in original + manifest}
    for r in manifest:
        p = paths[r["id"]]
        assert p.parent == docs and p.suffix == ".md"
        assert hashlib.sha256(p.read_bytes()).hexdigest() == r["sha256"]
        text = p.read_text("utf-8")
        assert text.startswith(f"# {r['id']} ") and text.count("\n## ") >= 3
        assert len(text.split()) >= 250 and "| ---" in text
        refs = re.findall(r"\[([A-Z]+-\d+)\]\(<(.+?)>\)", text)
        assert [code for code, _ in refs if code.startswith(r["series"])] == r["related"]
        for code, target in refs:
            assert (docs / target).resolve() == paths[code].resolve()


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

    extra = {
        json.loads(row)["file"]
        for row in (DATA / "advanced-manifest.jsonl").read_text("utf-8").splitlines()
    }
    for size, questions in ((150, base), (188, full), ("188-v2", full), ("988-v2", full)):
        allowed = names | extra if size == "988-v2" else names
        path = DATA / "results" / f"{size}.jsonl"
        rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        for row, item in zip(rows, questions, strict=True):
            assert row["id"] == item.id
            assert row["ranks"].keys() == {"keyword", "vector", "hybrid"}
            assert len(row["supported"]) == len(item.evidence)
            assert all(len(group) == len(item.evidence) for group in row["ranks"].values())
            assert all(s["file"] in allowed for s in row["sources"])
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
