import json
from collections.abc import AsyncGenerator, Sequence
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.modules.usage.models import LLMUsage
from app.providers.llm.base import GenerationOptions, LLMProvider, Message, StreamEvent, TextDelta
from app.providers.llm.errors import LLMUnavailableError
from app.providers.recipients import LOCAL
from tests.integration.helpers import create_workspace, sign_up, upload
from tests.integration.test_ask import StubLLM, install

pytestmark = pytest.mark.integration


def events(response: Response) -> list[tuple[str, dict[str, Any]]]:
    assert response.status_code == 200, response.text
    return [
        (name.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for block in response.text.strip().split("\n\n")
        if not block.startswith(":")
        for name, data in [block.splitlines()]
    ]


async def test_jwt_follow_up(client: AsyncClient, connection: AsyncConnection) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await client.patch(
        path, json={"settings": {"search_mode": "keyword", "query_rewriting_enabled": True}}
    )
    await upload(client, path, "JWT access token действует 15 минут.")
    chat = (await client.post(f"{path}/conversations", json={"title": "JWT"})).json()
    messages = f"/conversations/{chat['id']}/messages"
    first = await client.post(messages, json={"question": "Как работает JWT-авторизация?"})
    assert first.json()["status"] == "answered", first.text
    follow_up = {"question": "А сколько он живёт?"}
    stream = events(await client.post(f"{messages}/stream", json=follow_up))
    name, result = stream[-1]
    assert name == "completed" and "15 минут" in result["answer"]
    assert result["status"] == "answered"
    history = (await client.get(messages)).json()["items"]
    assert history[-1]["id"] == result["message_id"]
    assert history[-1]["sources"] == result["sources"]
    assert history[-2]["content"] == follow_up["question"]
    assert list(
        await connection.scalars(select(LLMUsage.operation).where(LLMUsage.operation == "rewrite"))
    ) == ["rewrite", "rewrite"]
    assert (await client.post(f"{path}/ask", json=follow_up)).json()[
        "status"
    ] == "insufficient_context"


async def test_stream_and_cached_answer(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    document = await upload(client, path, "Access tokens expire after 15 minutes.")
    question = {"question": "When do access tokens expire?"}
    response = await client.post(f"{path}/ask/stream", json=question)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    start, sources, *tokens, end = events(response)
    assert start == ("retrieval_started", {})
    assert sources == ("sources", {"count": 1})
    assert len(tokens) > 1 and all(name == "token" for name, _ in tokens)
    name, result = end
    assert name == "completed" and UUID(result["message_id"])
    assert result["answer"] == "".join(data["text"] for _, data in tokens)
    assert result["sources"][0]["document_id"] == document
    assert result["usage"]["input_tokens"] > 0
    cached = (await client.post(f"{path}/ask", json=question)).json()
    assert cached["answer"] == result["answer"] and cached["usage"]["input_tokens"] == 0


class BrokenStream(LLMProvider):
    name = "broken"
    vendor = LOCAL

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        yield TextDelta("Partial")
        raise LLMUnavailableError


async def test_error_after_first_token_never_switches_model(
    client: AsyncClient, app: FastAPI, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Access token")
    backup = StubLLM(connection, "Other [1]")
    install(app, BrokenStream(), backup)
    chat = (await client.post(f"{path}/conversations")).json()
    messages = f"/conversations/{chat['id']}/messages"
    response = await client.post(f"{messages}/stream", json={"question": "Access token?"})
    stream = events(response)
    assert [name for name, _ in stream] == ["retrieval_started", "sources", "token", "error"]
    assert stream[-1][1]["code"] == "llm_unavailable"
    assert backup.prompts == []
    answer = (await client.get(messages)).json()["items"][-1]
    assert answer["status"] == "failed" and answer["content"] == "Partial"
