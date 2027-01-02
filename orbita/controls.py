"""Ask the same 20 expansion questions while withholding all expansion files via API filters."""

import argparse
import json
from contextlib import closing

from seed import CONFIG, DATA, corpus, listing, post, read, require, session, snapshot_size


def run(tag):
    c, root = session()
    with closing(c):
        ws = c.get(root).raise_for_status().json()
        require(CONFIG.items() <= ws["settings"].items(), "Unexpected settings")
        docs = listing(c, root)
        size = snapshot_size(docs)
        # Sample every subject area within the API limit of 100 explicit IDs.
        names = [n for i, n in enumerate(corpus(150)) if i % 3 != 2]
        ids = [docs[n]["id"] for n in names]
        qs = [q for q in read(DATA / "questions-150.jsonl") if not q["answerable"]]
        require(len(ids) == 100 and len(qs) == 20, "Bad control sample")
        results = []
        for q in qs:
            a = post(
                c, root + "/ask", json={"question": q["question"], "filters": {"document_ids": ids}}
            )
            require(not a["degraded"] and a["usage"]["input_tokens"] > 0, q["id"])
            require(all(s["document_id"] in ids for s in a["sources"]), q["id"])
            results.append(
                {
                    "id": q["id"],
                    "status": a["status"],
                    "answer": a["answer"],
                    "files": [s["filename"] for s in a["sources"]],
                }
            )
        require(
            c.get(root).raise_for_status().json()["index_version"] == ws["index_version"],
            "Index changed",
        )
        print(
            tag, sum(r["status"] == "insufficient_context" for r in results), "refusals out of 20"
        )
        suffix = "-988" if size == 988 else ""
        path = DATA / "results" / f"controls-{tag}{suffix}.jsonl"
        path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results),
            encoding="utf-8",
            newline="\n",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", choices=["v2"], nargs="?", default="v2")
    run(parser.parse_args().tag)
