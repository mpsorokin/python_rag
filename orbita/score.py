"""Recompute the audit statistics from the saved API responses, entirely offline."""

import argparse
import math
import re
from collections import Counter
from statistics import mean, median

from seed import DATA, corpus, read, require


def matches(answer, anchors):
    # A [1] citation must never satisfy an answer that requires the number 1.
    text = re.sub(r"\[\d+\]", "", answer.casefold()).replace("ё", "е")
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    text = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", text)

    def has(option):
        token = option.casefold().replace("ё", "е").replace(",", ".")
        if token[0].isdigit():
            return bool(
                re.search(r"(?<!\d)(?<!\d[.:])" + re.escape(token) + r"(?!\d|[.:]\d)", text)
            )
        return token in text

    return all(any(has(option) for option in group.split("|")) for group in anchors)


def snapshot(size, *, improved=False):
    docs = corpus(size)
    qs = read(DATA / ("questions-150.jsonl" if size == 150 else "questions.jsonl"))
    suffix = "-v2" if improved else ""
    rows = read(DATA / "results" / f"{size}{suffix}.jsonl")
    require(len(qs) == len(rows) == len({q["question"] for q in qs}) == 200, size)
    for q, r in zip(qs, rows, strict=True):
        require(r["id"] == q["id"] and bool(q["evidence"]) == q["answerable"], q["id"])
        require(all(e["document"] in docs for e in q["evidence"]), q["id"])
        require(len(r["supported"]) == len(q["evidence"]), q["id"])
        require(all(len(locs) == len(q["evidence"]) for locs in r["ranks"].values()), q["id"])
        r.update(category=q["category"], question=q["question"], available=q["answerable"])
        r["cited"] = q["answerable"] and all(r["supported"])
        r["anchor"] = (
            q["answerable"]
            and r["status"] == "answered"
            and matches(r["answer"], q["must_include"])
        )
        r["joint"] = r["cited"] and r["anchor"]
    return rows


def complete(row, mode="hybrid", k=5):
    return row["available"] and all(rank and rank <= k for rank in row["ranks"][mode])


def report(title, rows):
    print(title, len(rows), dict(Counter(r["status"] for r in rows)))
    times = sorted(r["latency_ms"] for r in rows)
    print("Latency ms p50/p95", median(times), times[math.ceil(0.95 * len(times)) - 1])
    eligible = [r for r in rows if r["available"]]
    if not eligible:
        return
    print(
        len(eligible),
        "eligible",
        {key: sum(r[key] for r in eligible) for key in ("cited", "anchor", "joint")},
    )
    print(
        "answered with all evidence at 5",
        sum(complete(r) and r["status"] == "answered" for r in eligible),
    )
    for mode in ("keyword", "vector", "hybrid"):
        ranks = [[x or 0 for x in r["ranks"][mode]] for r in eligible]
        total = sum(len(v) for v in ranks)
        mrr = mean(max(1 / x if x else 0 for x in v) for v in ranks)
        hit = sum(any(x == 1 for x in v) for v in ranks)
        recall = sum(sum(0 < x <= 5 for x in v) for v in ranks)
        print(
            mode,
            "first",
            hit,
            "all @5/20",
            *[sum(complete(r, mode, k) for r in eligible) for k in (5, 20)],
            "MRR",
            round(mrr, 4),
            "quotes@5",
            recall,
            "/",
            total,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument(
        "--advanced", action="store_true", help="Compare v2 on 188 and 988 files"
    )
    comparison.add_argument(
        "--expansion", action="store_true", help="Compare the original 150 and 188 file snapshots"
    )
    args = parser.parse_args()
    if args.advanced:
        names = ("188-v2", "988-v2")
        before, after = snapshot(188, improved=True), snapshot(988, improved=True)
    elif args.expansion:
        names = ("150", "188")
        before, after = snapshot(150), snapshot(188)
    else:
        names = ("v1", "v2")
        before, after = snapshot(188), snapshot(188, improved=True)
    pairs = list(zip(before, after, strict=True))
    require(all(a["question"] == b["question"] for a, b in pairs), "Unpaired questions")
    for name, rows in zip(names, (before, after), strict=True):
        report(name, rows)
        for category in ("single", "multi_document", "expansion"):
            report(category, [r for r in rows if r["category"] == category])
        print("joint misses", [r["id"] for r in rows if r["available"] and not r["joint"]])
    if args.expansion:
        for rows in (before, after):
            report(
                "Shared questions",
                [r for r, (a, _) in zip(rows, pairs, strict=True) if a["available"]],
            )
    elif not args.advanced:
        ids = [r["id"] for r in after if r["category"] == "expansion"]
        for tag in ("v1", "v2"):
            controls = read(DATA / "results" / f"controls-{tag}.jsonl")
            require([r["id"] for r in controls] == ids, "Unpaired control questions")
            print(tag, "withheld", dict(Counter(r["status"] for r in controls)))
        for tag in ("before-scope", "v2"):
            probes = read(DATA / "results" / f"partial-{tag}.jsonl")
            print(
                tag,
                "partial",
                dict(Counter(r["status"] for r in probes)),
                "cited",
                sum(r["supported"] for r in probes),
            )
    for key in ("retrieval", "joint", "cited"):

        def passed(r, metric=key):
            return complete(r) if metric == "retrieval" else r[metric]

        for direction in (True, False):
            print(
                key,
                "gains" if direction else "losses",
                [
                    a["id"]
                    for a, b in pairs
                    if a["available"] and passed(a) != direction and passed(b) == direction
                ],
            )


if __name__ == "__main__":
    main()
