"""Run a paired retrieval and answer audit through a local FastAPI workspace."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from time import monotonic

from seed import CONFIG, DATA, LOCAL, corpus, listing, post, read, require, save, session

MODES = ("keyword", "vector", "hybrid")


def normalize(text):
    return " ".join(text.casefold().split())


def published(c, root, size):
    files = corpus(size)
    docs = listing(c, root)
    require(files.keys() == docs.keys(), "Wrong inventory")
    chunks = {}
    for name, d in docs.items():
        require(
            d["status"] == "ready" and d["searchable"] and d["sha256"] == files[name]["sha256"],
            name,
        )
        page = (
            c.get(f"/documents/{d['id']}/chunks", params={"page_size": 100})
            .raise_for_status()
            .json()
        )
        require(len(page["items"]) == page["total"] > 0, name)
        for chunk in page["items"]:
            chunks[chunk["id"]] = (name, chunk["chunk_index"], normalize(chunk["content"]))
    save(LOCAL / f"chunks-{size}.json", chunks)
    return chunks


def labels(q, chunks):
    found = []
    for e in q["evidence"]:
        ids = {
            k
            for k, (name, _, text) in chunks.items()
            if name == e["document"] and normalize(e["quote"]) in text
        }
        require(ids, f"{q['id']}: unpublished quote in {e['document']}")
        found.append(ids)
    return found


def run(size, restart=False):
    qs = read(DATA / ("questions-150.jsonl" if size == 150 else "questions.jsonl"))
    require(len(qs) == len({q["id"] for q in qs}) == 200, "Question IDs")
    label = f"{size}-v2"
    c, root = session()
    with closing(c):
        ws = c.get(root).raise_for_status().json()
        require(CONFIG.items() <= ws["settings"].items(), "Unexpected settings")
        chunks = published(c, root, size)
        gold = {q["id"]: labels(q, chunks) for q in qs}
        print(
            size,
            len(chunks),
            "chunks verified,",
            sum(map(len, gold.values())),
            "quotes",
            flush=True,
        )

        def one(q):
            expected = gold[q["id"]]
            row = {"id": q["id"], "ranks": {}}
            for mode in MODES:
                payload = {"query": q["question"], "top_k": 20, "options": {"search_mode": mode}}
                result = post(c, root + "/retrieve", json=payload)
                require(not result["degraded"] and result["search_mode"] == mode, mode)
                hits = result["items"]
                row["ranks"][mode] = [
                    next((i for i, h in enumerate(hits, 1) if h["chunk_id"] in ids), None)
                    for ids in expected
                ]
            response = post(c, root + "/ask", json={"question": q["question"]})
            require(not response["degraded"], q["id"])
            require(
                response["usage"]["input_tokens"] > 0,
                f"{q['id']}: cached answer. Wait for answer TTL or use a fresh version.",
            )
            row.update({key: response[key] for key in ("answer", "status", "latency_ms", "usage")})
            cited = {s["chunk_id"] for s in response["sources"]}
            row["sources"] = [
                {"n": s["source_id"], "file": s["filename"], "chunk": chunks[s["chunk_id"]][1]}
                for s in response["sources"]
            ]
            row["supported"] = [bool(ids & cited) for ids in expected]
            return row

        partial = LOCAL / f"partial-{label}.jsonl"
        index = ws["id"] + ":" + str(ws["index_version"])
        state = LOCAL / f"state-{label}.json"
        if (
            restart
            or not partial.exists()
            or not state.exists()
            or json.loads(state.read_bytes())
            != {
                "index": index,
                "questions": qs,
            }
        ):
            partial.write_bytes(b"")
            save(state, {"index": index, "questions": qs})
        done = read(partial)
        require(
            [r["id"] for r in done] == [q["id"] for q in qs[: len(done)]], "Unexpected checkpoint"
        )
        start = monotonic()
        with (
            partial.open("a", encoding="utf-8", newline="\n") as out,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            for n, row in enumerate(pool.map(one, qs[len(done) :]), len(done) + 1):
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                if n % 10 == 0 or n == 1:
                    print(n, round(monotonic() - start, 1), "s", flush=True)
        require(
            c.get(root).raise_for_status().json()["index_version"] == ws["index_version"],
            "Index changed during evaluation",
        )
        require(len(read(partial)) == 200, "Incomplete")
        (DATA / "results").mkdir(exist_ok=True)
        (DATA / "results" / f"{label}.jsonl").write_bytes(partial.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("size", type=int, choices=(150, 188, 988))
    parser.add_argument("--restart", action="store_true", help="Discard this stage's checkpoint")
    args = parser.parse_args()
    run(args.size, args.restart)
