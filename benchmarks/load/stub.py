"""OpenAI-compatible stand-in for the providers, with latencies measured on the real model.

MiniMax-M3.1-Flash at medium effort took 1.85 s per answer on average, and its first token
arrived within 2.95 s at p95 (benchmarks/README.md). The embedding latency is an assumption.
"""

import asyncio
import json
import random
import re
from collections.abc import AsyncIterator
from hashlib import shake_256
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

ANSWER = "According to the document, the value is defined in the first section [1]. " * 3
mode = {"minimax": "ok"}
calls = {"chat": 0, "embeddings": 0}


def latency(median: float, sigma: float) -> float:
    return random.lognormvariate(0, sigma) * median


async def control(request: Request) -> Response:
    """Modes of the primary provider: ok, down (an immediate 503) or hang (no response)."""
    if request.method == "POST":
        mode.update(await request.json())
    return JSONResponse({**mode, **calls})


async def embeddings(request: Request) -> Response:
    body = await request.json()
    calls["embeddings"] += 1
    await asyncio.sleep(latency(0.15, 0.4))
    data = [
        {
            "index": index,
            "embedding": [(byte - 127.5) / 128 for byte in shake_256(text.encode()).digest(1024)],
        }
        for index, text in enumerate(body["input"])
    ]
    tokens = sum(len(text) // 4 + 1 for text in body["input"])
    usage = {"prompt_tokens": tokens, "total_tokens": tokens}
    return JSONResponse({"model": body["model"], "data": data, "usage": usage})


async def chat(request: Request) -> Response:
    provider = request.path_params["provider"]
    body: dict[str, Any] = await request.json()
    calls["chat"] += 1
    if mode.get(provider) == "down":
        return JSONResponse({"error": {"message": "overloaded"}}, 503)
    if mode.get(provider) == "hang":
        await asyncio.sleep(600)
    prompt = "\n".join(message["content"] for message in body["messages"])
    candidates = len(re.findall(r"<candidate ", prompt))
    answer = json.dumps({"ranking": list(range(1, candidates + 1))}) if candidates else ANSWER

    async def events() -> AsyncIterator[str]:
        await asyncio.sleep(latency(1.5, 0.41))
        words = re.findall(r"\S+\s*", answer)
        for start in range(0, len(words), 3):
            delta = {"content": "".join(words[start : start + 3])}
            yield event(choices=[{"index": 0, "delta": delta, "finish_reason": None}])
            await asyncio.sleep(0.02)
        yield event(choices=[{"index": 0, "delta": {}, "finish_reason": "stop"}])
        usage = {"prompt_tokens": len(prompt) // 4, "completion_tokens": 200}
        yield event(choices=[], usage={**usage, "total_tokens": sum(usage.values())})
        yield "data: [DONE]\n\n"

    def event(**fields: Any) -> str:
        chunk = {"id": "stub", "object": "chat.completion.chunk", "created": 0}
        return f"data: {json.dumps({**chunk, 'model': body['model'], **fields})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


app = Starlette(
    routes=[
        Route("/control", control, methods=["GET", "POST"]),
        Route("/{provider}/v1/chat/completions", chat, methods=["POST"]),
        Route("/{provider}/v1/embeddings", embeddings, methods=["POST"]),
    ]
)
