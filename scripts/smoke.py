"""Check login, search and a cited streamed answer before opening traffic.

Pipe this file into the API container, so that it also works with an older image:
docker compose exec -T -e SMOKE_EMAIL -e SMOKE_PASSWORD api python - < scripts/smoke.py
The account must exist. The first run creates a workspace with one reference document.
Every run makes real model calls.
"""

import json
import os
import time
from typing import Any
from uuid import uuid4

import httpx

NAME = "release-check"
TEXT = "Access tokens expire after 15 minutes."
QUESTION = "When do access tokens expire?"


def question() -> str:
    """Avoid the answer cache. Otherwise a repeated check would not reach the model."""
    return f"{QUESTION} (check {uuid4().hex[:8]})"


def expect(condition: object, problem: str) -> None:
    if not condition:
        raise SystemExit(f"Release check failed: {problem}")


def find(api: httpx.Client, path: str, key: str, value: str) -> dict[str, Any] | None:
    page = 1
    while items := api.get(path, params={"page": page}).raise_for_status().json()["items"]:
        for item in items:
            if item[key] == value:
                return dict(item)
        page += 1
    return None


def wait_ready(api: httpx.Client, document: str, seconds: float = 120) -> None:
    deadline = time.monotonic() + seconds
    while True:
        state = api.get(f"/documents/{document}/status").raise_for_status().json()
        if state["status"] == "ready":
            return
        expect(state["status"] != "failed", "indexing failed")
        expect(time.monotonic() < deadline, f"indexing is still {state['status']}")
        time.sleep(0.5)


def stream(api: httpx.Client, conversation: str) -> tuple[dict[str, Any], int, int]:
    """Return the completed event and the milliseconds to the first token and to the end."""
    started, first, event = time.monotonic(), None, ""
    path = f"/conversations/{conversation}/messages/stream"
    with api.stream("POST", path, json={"question": question()}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            elapsed = round((time.monotonic() - started) * 1000)
            if line.startswith("event: "):
                event = line.removeprefix("event: ")
                if event == "token" and first is None:
                    first = elapsed
            elif line.startswith("data: ") and event == "completed":
                expect(first is not None, "no token before completion")
                return json.loads(line.removeprefix("data: ")), first or 0, elapsed
    raise SystemExit("Release check failed: the stream ended without a completed event")


def check(api: httpx.Client, email: str, password: str) -> dict[str, int]:
    credentials = {"email": email, "password": password}
    token = api.post("/auth/login", json=credentials).raise_for_status().json()["access_token"]
    api.headers["Authorization"] = f"Bearer {token}"
    workspace = find(api, "/workspaces", "name", NAME) or (
        api.post("/workspaces", json={"name": NAME}).raise_for_status().json()
    )
    path = f"/workspaces/{workspace['id']}"
    document = find(api, f"{path}/documents", "filename", f"{NAME}.txt")
    if document is None:
        files = {"file": (f"{NAME}.txt", TEXT)}
        document = api.post(f"{path}/documents", files=files).raise_for_status().json()
        wait_ready(api, document["id"])

    query = {"query": QUESTION, "filters": {"filename": f"{NAME}.txt"}}
    hits = api.post(f"{path}/search", json=query).raise_for_status().json()["items"]
    expect(any(hit["document_id"] == document["id"] for hit in hits), "document not found")

    conversation = api.post(f"{path}/conversations").raise_for_status().json()["id"]
    try:
        answer, first, total = stream(api, conversation)
    finally:
        api.delete(f"/conversations/{conversation}")
    expect(answer["status"] == "answered", f"answer status is {answer['status']}")
    cited = {source["document_id"] for source in answer["sources"]}
    expect(document["id"] in cited, "the answer does not cite the document")
    return {"first_token_ms": first, "completed_ms": total}


def main() -> None:
    url = os.environ.get("SMOKE_URL", "http://127.0.0.1:8000") + "/api/v1"
    with httpx.Client(base_url=url, timeout=120, trust_env=False) as api:
        print(json.dumps(check(api, os.environ["SMOKE_EMAIL"], os.environ["SMOKE_PASSWORD"])))


if __name__ == "__main__":
    main()
