"""Cache keys contain no cleartext queries or filters."""

import json
from hashlib import sha256
from uuid import UUID

QUERY_TTL = 24 * 3600
RETRIEVAL_TTL = 300
ANSWER_TTL = 600
# Long enough to share a failure among waiting requests, short enough to recover quickly.
DEGRADED_TTL = 10
SETTINGS_TTL = 300
PROGRESS_TTL = 3600


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def embedding(workspace: UUID, model: str, dimensions: int, text: str, *, query: bool) -> str:
    kind = "q" if query else "d"
    return f"emb:{kind}:{workspace}:{model}:{dimensions}:{_digest(text)}"


def retrieval(workspace: UUID, version: int, model: str, settings: object, query: str) -> str:
    options = json.dumps(settings, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return f"ret:{workspace}:{version}:{model}:{_digest(options)}:{_digest(query)}"


def answer(
    workspace: UUID,
    version: int,
    model: str,
    prompt: str,
    settings: object,
    question: str,
    history: str,
) -> str:
    options = json.dumps(settings, sort_keys=True, separators=(",", ":"), allow_nan=False)
    request = json.dumps([history, question], ensure_ascii=False)
    return f"llm:{workspace}:{version}:{model}:{prompt}:{_digest(options)}:{_digest(request)}"


def workspace_settings(workspace: UUID, version: int) -> str:
    return f"ws:{workspace}:{version}"


def progress(job: UUID, attempt: int) -> str:
    return f"job:{job}:{attempt}:progress"
