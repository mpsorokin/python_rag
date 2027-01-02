"""Ask both halves of each two-file question with only one reference file visible at a time."""

import json
from collections import Counter
from contextlib import closing

from bench import labels, published
from seed import CONFIG, DATA, listing, post, read, require, session, snapshot_size


def run():
    c, root = session()
    with closing(c):
        ws = c.get(root).raise_for_status().json()
        require(CONFIG.items() <= ws["settings"].items(), "Unexpected settings")
        docs = listing(c, root)
        size = snapshot_size(docs)
        chunks = published(c, root, size)
        rows = []
        for q in read(DATA / "questions.jsonl"):
            if len(q["evidence"]) != 2:
                continue
            for evidence, ids in zip(q["evidence"], labels(q, chunks), strict=True):
                name = evidence["document"]
                doc_id = docs[name]["id"]
                payload = {"question": q["question"], "filters": {"document_ids": [doc_id]}}
                response = post(c, root + "/ask", json=payload)
                require(not response["degraded"] and response["usage"]["input_tokens"] > 0, q["id"])
                cited = {s["chunk_id"] for s in response["sources"]}
                require(all(chunks[key][0] == name for key in cited), q["id"])
                rows.append(
                    {
                        "id": q["id"],
                        "visible": name,
                        "status": response["status"],
                        "answer": response["answer"],
                        "cited": [chunks[s["chunk_id"]][1] for s in response["sources"]],
                        "supported": bool(cited & ids),
                    }
                )
        require(len(rows) == 60, "Unexpected number of two-file probes")
        require(
            c.get(root).raise_for_status().json()["index_version"] == ws["index_version"],
            "Index changed",
        )
        print(Counter(r["status"] for r in rows), sum(r["supported"] for r in rows), "cited")
        suffix = "-988" if size == 988 else ""
        path = DATA / "results" / f"partial-v2{suffix}.jsonl"
        path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
            newline="\n",
        )


if __name__ == "__main__":
    run()
