"""Summarize an evaluation JSON export. Resample questions, never individual repetitions."""

import argparse
import json
from collections import defaultdict
from datetime import UTC
from hashlib import sha256
from math import ceil
from pathlib import Path
from random import Random
from statistics import fmean
from typing import Any

from app.modules.evaluations.config import SEED, Experiment
from app.modules.evaluations.router import Report, Result
from app.modules.evaluations.scoring import Verdict

METRICS = (
    "recall5",
    "precision5",
    "mrr",
    "ndcg5",
    "faithfulness",
    "relevance",
    "citation_accuracy",
    "abstention",
    "false_refusal",
    "false_answer",
    "ttft_ms",
    "latency_ms",
    "cost_usd",
    "judge_usd",
)


def by_question(rows: list[Result], metric: str) -> dict[str, float]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if (value := row.metrics.get(metric)) is not None:
            grouped[row.question_id].append(value)
    return {k: fmean(v) for k, v in grouped.items()}


def bootstrap(values: list[float]) -> tuple[float, float]:
    rng = Random(SEED)  # noqa: S311 - reproducible resampling
    means = sorted(fmean(rng.choices(values, k=len(values))) for _ in range(5000))
    return means[124], means[4874]


def paired(left: dict[str, float], right: dict[str, float]) -> list[float]:
    return [right[k] - left[k] for k in sorted(left.keys() & right.keys())]


def fmt(value: float, metric: str) -> str:
    if metric.endswith("_usd"):
        return f"{value:.7f}"
    return f"{value:.1f}" if metric.endswith("_ms") else f"{value:.4f}"


def summary(report: Report) -> str:
    if not report.results:
        raise ValueError("No checkpoints")
    cfg = report.configuration
    names = [k for k in cfg["variants"] if any(r.variant == k for r in report.results)]
    names.sort(key=lambda name: (name != "reference", name))
    groups = {v: [r for r in report.results if r.variant == v] for v in names}
    metrics = [m for m in METRICS if by_question(report.results, m)]
    params = cfg["parameters"]
    generated = any("answer" in row.details for row in report.results)
    if generated:
        model = params.get("llm_answer_model", "unknown")
        effort = params.get("llm_answer_effort", "unknown")
        title = f"{model} · {effort} effort"
    else:
        title = "Retrieval only"
    split = "test" if cfg["experiment"]["suite"] == "test" else "development"
    lines = [
        f"# {title} · {cfg['experiment']['suite']}",
        "",
        f"Started {report.created_at.astimezone(UTC):%Y-%m-%d %H:%M:%S UTC} · {report.status}",
        "",
        f"Run `{report.id}` · {split} split · {cfg['repetitions']} repetition(s) per variant",
        "",
        f"Judge · {params.get('llm_utility_model', 'unknown')} "
        f"({params.get('llm_utility_effort', 'unknown')} effort)"
        if generated
        else "No answer or judge model was invoked.",
        "",
        "Search modes · "
        + ", ".join(sorted({s.get("search_mode", "unknown") for s in cfg["variants"].values()})),
        "",
        f"{len(report.results)} rows. USD {report.spent_usd:f} metered, "
        f"{report.reserved_usd:f} reserved.",
        "",
        f"Dataset `{report.dataset_version}` · `{cfg['dataset_sha256']}`",
        "",
        f"Commit `{report.commit}` · source `{cfg['code_sha256']}`",
        "",
        "<details><summary>Provider and retrieval settings</summary>",
        "",
        "```json",
        json.dumps({"providers": params, "variants": cfg["variants"]}, sort_keys=True, indent=2),
        "```",
        "",
        "</details>",
        "",
        "## Means by question",
        "",
        "Scores are fractions. Latency is in milliseconds. Query cost excludes judging and "
        "indexing. A dash means no eligible observations. The interval table gives sample sizes.",
        "",
        "| Variant | Group | Rows | " + " | ".join(metrics) + " |",
        "|---|---|---:|" + "---:|" * len(metrics),
    ]
    for name, rows in groups.items():
        categories = sorted({r.category for r in rows})
        subsets = {"all": rows, **{c: [r for r in rows if r.category == c] for c in categories}}
        if cfg["repetitions"] > 1:
            for i in range(1, cfg["repetitions"] + 1):
                subsets[f"run {i}"] = [r for r in rows if r.repetition == i]
        for label, subset in subsets.items():
            cells = []
            for m in metrics:
                points = by_question(subset, m)
                cells.append(fmt(fmean(points.values()), m) if points else "—")
            lines.append(f"| {name} | {label} | {len(subset)} | " + " | ".join(cells) + " |")
    lines += ["", "## Coverage and latency", ""]
    for name, rows in groups.items():
        times = []
        for m in ("ttft_ms", "latency_ms"):
            values = sorted(x for r in rows if (x := r.metrics.get(m)) is not None)
            if values:
                times.append(f"{m} p95 {values[ceil(0.95 * len(values)) - 1]:.1f}")
        skipped = sum(bool(r.details.get("degraded")) for r in rows)
        missing = sum("judge_error" in r.details for r in rows)
        judged = sum("verdict" in r.details for r in rows)
        lines.append(
            f"- {name} · {', '.join(times)} · degraded {skipped} · judged {judged} "
            f"· judge errors {missing}"
        )
    lines += [
        "",
        "## Question bootstrap, 95% intervals",
        "",
        "| Variant | Metric | n | Mean [95% CI] | Paired n | Difference vs "
        + names[0]
        + " [95% CI] | Includes zero |",
        "|---|---|---:|---|---:|---|---|",
    ]
    for name, rows in groups.items():
        for m in metrics:
            points = by_question(rows, m)
            if not points:
                continue
            values = [points[k] for k in sorted(points)]

            def interval(sample: list[float], metric: str = m) -> str:
                lo, hi = bootstrap(sample)
                return f"{fmt(fmean(sample), metric)} [{fmt(lo, metric)}, {fmt(hi, metric)}]"

            diff = paired(by_question(groups[names[0]], m), points) if name != names[0] else []
            delta = zero = "—"
            if diff:
                lo, hi = bootstrap(diff)
                delta = f"{fmt(fmean(diff), m)} [{fmt(lo, m)}, {fmt(hi, m)}]"
                zero = "yes" if lo <= 0 <= hi else "no"
            lines.append(
                f"| {name} | {m} | {len(values)} | {interval(values)} "
                f"| {len(diff)} | {delta} | {zero} |"
            )
    return "\n".join(lines) + "\n"


def compare(baseline: Report, report: Report) -> str:
    """Compare two complete exports using only the observations present in both."""
    for key in ("dataset_sha256", "variants", "questions", "repetitions"):
        if baseline.configuration[key] != report.configuration[key]:
            raise ValueError(f"Different {key} in baseline")
    if report.status != "completed" or baseline.status != "completed":
        raise ValueError("Both runs must be complete")
    params = baseline.configuration["parameters"]
    title = "## Paired changes from the baseline run"
    if "llm_answer_model" in params:
        title = (
            f"## Paired changes from {params['llm_answer_model']} "
            f"({params['llm_answer_effort']} effort)"
        )
    lines = [
        "",
        title,
        "",
        f"Current minus baseline `{baseline.id}`. Average repetitions within question first.",
        "",
        "| Variant | Metric | Paired n | Change | 95% CI | Includes zero |",
        "|---|---|---:|---:|---|---|",
    ]
    for name in sorted(report.configuration["variants"]):
        left = [r for r in baseline.results if r.variant == name]
        right = [r for r in report.results if r.variant == name]
        for m in METRICS:
            diff = paired(by_question(left, m), by_question(right, m))
            if diff:
                lo, hi = bootstrap(diff)
                zero = "yes" if lo <= 0 <= hi else "no"
                lines.append(
                    f"| {name} | {m} | {len(diff)} | {fmt(fmean(diff), m)} "
                    f"| [{fmt(lo, m)}, {fmt(hi, m)}] | {zero} |"
                )
    return "\n".join(lines) + "\n"


def review_set(report: Report) -> dict[str, Result]:
    if report.configuration["experiment"]["suite"] not in ("dev", "keyword-dev"):
        raise ValueError("Calibrate on dev only")
    eligible = {
        f"{r.variant}/{r.repetition}/{r.question_id}": r
        for r in report.results
        if "verdict" in r.details
    }
    selected: dict[str, Result] = {}
    seen = set()
    for key in sorted(eligible, key=lambda k: sha256(f"{SEED}:{k}".encode()).digest()):
        row = eligible[key]
        if row.question_id not in seen:
            selected[key] = row
            seen.add(row.question_id)
        if len(selected) == 20:
            return selected
    raise ValueError("Need 20 distinct dev questions with successful judgments")


def export_review(report: Report, path: Path) -> None:
    exp = Experiment.model_validate(report.configuration["experiment"])
    questions = {q.id: q for q in exp.questions()}
    with path.open("x", encoding="utf-8") as file:
        for key, row in review_set(report).items():
            question = questions[row.question_id]
            item = {
                "run_id": str(report.id),
                "key": key,
                "question": question.question,
                "reference": question.expected_answer,
                "context": row.details["context"],
                "answer": row.details["answer"],
                "cited": row.details["cited"],
                "human": {"faithful": None, "relevant": None, "supported_ids": None},
            }
            print(json.dumps(item, ensure_ascii=False), file=file)


def agreement(report: Report, labels: list[dict[str, Any]]) -> str:
    selected = review_set(report)
    if len(labels) != 20 or {r["key"] for r in labels} != set(selected):
        raise ValueError("Expected exactly the 20 sampled dev answers")
    scores: dict[str, list[bool]] = defaultdict(list)
    for item in labels:
        row = selected[item["key"]]
        if item["run_id"] != str(report.id) or item["answer"] != row.details["answer"]:
            raise ValueError("Wrong run or answer")
        human = Verdict.model_validate(item["human"])
        judge = Verdict.model_validate(row.details["verdict"])
        scores["faithfulness"].append(human.faithful == judge.faithful)
        scores["relevance"].append(human.relevant == judge.relevant)
        scores["supported IDs"].append(set(human.supported_ids) == set(judge.supported_ids))
    return (
        "\n## Judge agreement\n\n"
        + "\n".join(f"- {k} · {sum(v)}/20 ({fmean(v):.0%})" for k, v in scores.items())
        + "\n"
    )


def archive(report: Report, markdown: str, root: Path = Path("benchmarks")) -> Path:
    """Keep the run date, scores and replay settings, without the bilingual answer texts."""
    created = report.created_at.astimezone(UTC)
    folder = root / created.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    exp = Experiment.model_validate(report.configuration["experiment"])
    name = f"{created:%H%M%S}-{exp.suite}-{report.id.hex[:8]}"
    output = folder / f"{name}.md"
    config = output.with_suffix(".json")
    config.write_text(
        json.dumps(report.configuration, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    output.write_text(markdown + f"\n[Replay configuration]({config.name})\n", encoding="utf-8")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--output", type=Path, help="Override the dated benchmarks archive")
    parser.add_argument("--review", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument(
        "--baseline",
        type=Path,
        action="append",
        default=[],
        help="Compare against a completed run. Repeat to include multiple baselines.",
    )
    args = parser.parse_args()
    report = Report.model_validate_json(args.export.read_bytes())
    markdown = summary(report)
    for path in args.baseline:
        markdown += compare(Report.model_validate_json(path.read_bytes()), report)
    if args.review:
        export_review(report, args.review)
    if args.labels:
        markdown += agreement(
            report,
            [json.loads(line) for line in args.labels.read_text(encoding="utf-8").splitlines()],
        )
    if args.output:
        args.output.write_text(markdown, encoding="utf-8")
    else:
        print(archive(report, markdown))


if __name__ == "__main__":
    main()
