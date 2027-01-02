"""Create and verify the two Orbita snapshots using the public local FastAPI endpoints."""

import argparse
import hashlib
import json
import secrets
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "datasets/orbita"
LOCAL = HERE / ".local"
URL = "http://127.0.0.1:18083/api/v1"
CONFIG = {
    "search_mode": "hybrid",
    "temperature": 0.0,
    "reranking_enabled": False,
    "query_rewriting_enabled": False,
    "multi_query_enabled": False,
    "semantic_cache_enabled": False,
    "adaptive_retrieval": False,
    "graph_retrieval": False,
    "agentic_retrieval": False,
    "context_top_k": 5,
    "retrieval_top_k": 20,
    "chunk_strategy": "structure",
    "chunk_size": 256,
    "chunk_overlap": 32,
    "citations_required": True,
}


def read(path):
    return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines() if row.strip()]


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    temp.replace(path)


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def corpus(stage):
    rows = read(DATA / "manifest.jsonl")
    require(
        len(rows) == len({r["file"] for r in rows}) == len({r["sha256"] for r in rows}) == 188,
        "manifest mismatch",
    )
    selected = {}
    for item in rows:
        if stage == 150 and item["stage"] != "base":
            continue
        path = DATA / item["stage"] / item["file"]
        require(
            hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], f"File changed: {path}"
        )
        selected[path.name] = item
    require(len(selected) == stage, "stage size mismatch")
    return selected


def post(client, path, **kwargs):
    r = client.post(path, **kwargs)
    if r.is_error:
        raise RuntimeError(f"{path} returned {r.status_code}: {r.text[:320]}")
    return None if r.status_code == 204 else r.json()


def session(create=False):
    LOCAL.mkdir(parents=True, exist_ok=True)
    file = LOCAL / "owner.json"
    c = httpx.Client(base_url=URL, timeout=100, trust_env=False)
    if not file.exists():
        require(create, "Run seed.py base first")
        login = {
            "email": f"orbita-{secrets.token_hex(5)}@example.com",
            "password": secrets.token_urlsafe(27),
        }
        post(c, "/auth/register", json=login)
        save(file, login)
    login = json.loads(file.read_text())
    token = post(c, "/auth/login", json=login)["access_token"]
    c.headers["Authorization"] = "Bearer " + token
    spaces = c.get("/workspaces").raise_for_status().json()["items"]
    if not spaces:
        require(create, "Workspace not found")
        spaces = [
            post(
                c,
                "/workspaces",
                json={"name": "Орбита · База знаний", "settings": CONFIG, "data_recipients": []},
            )
        ]
    require(
        len(spaces) == 1 and spaces[0]["name"] == "Орбита · База знаний", "Unexpected workspace"
    )
    w = spaces[0]
    require(
        w["embedding_model"] == "Qwen3-Embedding-0.6B-Q8_0"
        and w["data_recipients"] in ([], ["minimax"]),
        "Unexpected embeddings or data recipients",
    )
    return c, "/workspaces/" + w["id"]


def listing(c, root):
    result = {}
    for p in range(1, 4):
        response = (
            c.get(root + "/documents", params={"page_size": 100, "page": p})
            .raise_for_status()
            .json()
        )
        result.update({doc["filename"]: doc for doc in response["items"]})
        if len(result) == response["total"]:
            return result
    raise RuntimeError("Unexpected number of documents")


def wait_ready(c, root, expected):
    deadline = time.monotonic() + 1200
    last = -1
    while time.monotonic() < deadline:
        docs = listing(c, root)
        require(len(docs) == expected, f"Expected {expected} files, got {len(docs)}")
        for d in docs.values():
            if d["status"] == "failed":
                reason = c.get(f"/documents/{d['id']}/status").raise_for_status().json()["error"]
                raise RuntimeError(f"{d['filename']}: {reason}")
        ready = sum(d["status"] == "ready" and d["searchable"] for d in docs.values())
        if ready != last:
            print("Ready", ready, "/", len(docs), flush=True)
            last = ready
        if ready == expected:
            return docs
        time.sleep(2)
    raise RuntimeError("Timed out waiting for indexing")


def publish(c, root, files):
    docs = listing(c, root)
    require(
        set(docs) <= set(files), "Workspace contains other documents. Use a fresh isolated stack."
    )
    for name, row in files.items():
        if name in docs:
            require(docs[name]["sha256"] == row["sha256"], f"Content mismatch: {name}")
            continue
        path = DATA / row["stage"] / name
        doc = post(c, root + "/documents", files={"file": (name, path.read_bytes())})
        require(doc["sha256"] == row["sha256"], name)
        docs[name] = doc
        if len(docs) == 1:
            wait_ready(c, root, 1)
        if len(docs) % 25 == 0:
            print("Uploaded", len(docs), flush=True)
    return wait_ready(c, root, len(files))


def versions(c, docs):
    return {
        name: c.get(f"/documents/{d['id']}/status").raise_for_status().json()["version"]
        for name, d in docs.items()
    }


def totals(c, root):
    return {
        m: post(c, root + "/sql", json={"question": f"How many {m} by format?"})
        for m in ("documents", "chunks", "tokens", "bytes")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["base", "expand", "reindex", "check"])
    args = parser.parse_args()
    size = 150 if args.step == "base" else 188
    files = corpus(size)
    c, root = session(args.step == "base")
    with closing(c):
        if args.step in ("base", "expand"):
            if args.step == "expand":
                require(set(corpus(150)) <= set(listing(c, root)), "Missing initial corpus")
            docs = publish(c, root, files)
        else:
            docs = wait_ready(c, root, size)
            require(files.keys() == docs.keys(), "Wrong corpus")
        v = versions(c, docs)
        require(
            all(d["sha256"] == files[k]["sha256"] for k, d in docs.items()), "Snapshot mismatch"
        )
        if args.step == "reindex":
            start = time.monotonic()
            for index, doc in enumerate(docs.values(), 1):
                post(c, f"/documents/{doc['id']}/reindex")
                if index % 25 == 0:
                    print("Submitted", index, flush=True)
            docs = wait_ready(c, root, 188)
            latest = versions(c, docs)
            require(all(latest[k] > v[k] for k in v), "A version did not advance")
            seconds = round(time.monotonic() - start, 1)
            print("All versions advanced in", seconds, "seconds")
            v = latest
        require(
            all(d["sha256"] == files[k]["sha256"] and d["searchable"] for k, d in docs.items()),
            "Snapshot mismatch",
        )
        info = totals(c, root)
        require(info["documents"]["total"] == size, info)
        info["versions"] = dict(Counter(v.values()))
        info["index_version"] = c.get(root).raise_for_status().json()["index_version"]
        if args.step == "reindex":
            info["reindex_seconds"] = seconds
        save(LOCAL / (args.step + ".json"), info)
        if args.step in ("base", "expand", "reindex"):
            (DATA / "results").mkdir(exist_ok=True)
            save(DATA / "results" / (args.step + ".json"), info)
        print(info, flush=True)


if __name__ == "__main__":
    main()
