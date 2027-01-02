"""Check hybrid retrieval of each new case's exception, without calling an answer model."""

import json
import re
from contextlib import closing

from bench import normalize
from seed import CONFIG, DATA, listing, post, read, require, session, snapshot_size

RULE = re.compile(
    r"^Если (.+?), стандартную ветку приостанавливают\. (.+?)\. Решение подписывает ", re.M
)


def probes():
    rows = read(DATA / "advanced-manifest.jsonl")
    for item in rows:
        if item["kind"] != "policy":
            continue
        text = (DATA / "advanced" / item["file"]).read_text("utf-8")
        condition, action = RULE.findall(text)[0]
        question = f"{item['title'].split(' — ')[0]}. Что делать, если {condition}?"
        files = {r["file"] for r in rows if r["series"] == item["series"]}
        yield item["series"], question, action, files


def run():
    c, root = session()
    results = []
    with closing(c):
        ws = c.get(root).raise_for_status().json()
        require(CONFIG.items() <= ws["settings"].items(), "Unexpected settings")
        require(snapshot_size(listing(c, root)) == 988, "Expected the complete collection")
        for code, question, action, files in probes():
            response = post(
                c,
                root + "/retrieve",
                json={"query": question, "top_k": 20, "options": {"search_mode": "hybrid"}},
            )
            require(not response["degraded"] and response["search_mode"] == "hybrid", code)
            hit = next(
                (
                    (i, h["filename"])
                    for i, h in enumerate(response["items"], 1)
                    if h["filename"] in files and normalize(action) in normalize(h["content"])
                ),
                (None, None),
            )
            results.append(
                {"case": code, "query": question, "action": action, "rank": hit[0], "file": hit[1]}
            )
        require(
            c.get(root).raise_for_status().json()["index_version"] == ws["index_version"],
            "Index changed",
        )
    require(len(results) == 100, "Missing cases")
    for k in (1, 5, 20):
        print(f"Action at {k}", sum((r["rank"] or 21) <= k for r in results))
    (DATA / "results/cases-988.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in results),
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    run()
