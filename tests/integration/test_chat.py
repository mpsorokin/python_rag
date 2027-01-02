import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection
from starlette.types import Message as ASGIMessage

from app.modules.conversations.models import Conversation
from app.providers.llm.base import GenerationOptions, LLMProvider, Message, StreamEvent, TextDelta
from app.rag.tokens import estimate_tokens
from tests.integration.helpers import create_workspace, invite, sign_up, upload
from tests.integration.test_ask import StubLLM, install
from tests.integration.test_concurrency import concurrent_app, concurrent_client, isolated_db

pytestmark = pytest.mark.integration
__all__ = ["concurrent_app", "concurrent_client", "isolated_db"]


async def test_chat_and_answers_are_private_even_from_workspace_owner(client: AsyncClient) -> None:
    owner = await sign_up(client)
    path = await create_workspace(client, owner)
    viewer = await sign_up(client, "reader@example.com")
    await invite(client, path, owner, viewer, "viewer")
    client.headers.update(viewer.headers)
    chat = (await client.post(f"{path}/conversations")).json()
    url = f"/conversations/{chat['id']}"
    question = {"question": "Secret?"}
    answer = (await client.post(f"{url}/messages", json=question)).json()
    target = f"/messages/{answer['message_id']}"
    client.headers.update(owner.headers)
    assert (await client.get(f"{path}/conversations")).json()["total"] == 0
    assert (await client.get(f"{url}/messages")).status_code == 404
    assert (await client.post(f"{url}/messages/stream", json=question)).status_code == 404
    assert (await client.patch(url, json={"title": "oops"})).status_code == 404
    assert (await client.delete(url)).status_code == 404
    assert (await client.post(f"{target}/feedback", json={"rating": 1})).status_code == 404
    assert (await client.post(f"{target}/regenerate")).status_code == 404
    assert (await client.delete(f"{path}/members/{viewer.id}")).status_code == 204
    assert (await client.get(f"{url}/messages", headers=viewer.headers)).status_code == 404


async def test_variants_feedback_and_durable_snapshots(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    user = await sign_up(client)
    client.headers.update(user.headers)
    path = await create_workspace(client, user)
    document = await upload(client, path, "Token expires after 15 minutes.")
    chat = (await client.post(f"{path}/conversations")).json()
    url = f"/conversations/{chat['id']}"
    assert (await client.patch(url, json={"title": "New"})).json()["title"] == "New"
    messages = f"{url}/messages"
    original = (await client.post(messages, json={"question": "Token?"})).json()
    target = f"/messages/{original['message_id']}"
    for rating in [-1, 1]:
        assert (await client.post(f"{target}/feedback", json={"rating": rating})).status_code == 200
    assert (await client.post(f"/documents/{document}/reindex")).status_code == 202
    snapshot = (await client.get(messages)).json()["items"][1]["sources"][0]
    assert snapshot == {**original["sources"][0], "chunk_id": None}
    variant = (await client.post(f"{target}/regenerate")).json()
    assert variant["usage"]["input_tokens"] > 0
    assert variant["message_id"] != original["message_id"]
    assert (await client.delete(f"/documents/{document}")).status_code == 204
    await connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    question, first, second = (await client.get(messages)).json()["items"]
    assert question["role"] == "user"
    assert first["position"] == second["position"] and second["variant"] == 2
    assert first["feedback"]["rating"] == 1 and second["feedback"] is None
    assert first["sources"][0] == {**original["sources"][0], "chunk_id": None, "document_id": None}
    assert (await client.delete(url)).status_code == 204
    assert (await client.get(messages)).status_code == 404


async def test_background_summary_advances_after_window(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    app.state.settings = app.state.settings.model_copy(update={"chat_history_messages": 2})
    chat = (await client.post(f"{path}/conversations")).json()
    messages = f"/conversations/{chat['id']}/messages"
    ids = []
    for i in range(3):
        response = await client.post(messages, json={"question": f"Question {i}?"})
        ids.append(UUID(response.json()["message_id"]))
    row = (
        await connection.execute(select(Conversation.summary, Conversation.summary_message_id))
    ).one()
    assert row.summary and row.summary_message_id == ids[1]


async def test_long_chat_uses_bounded_history_and_regeneration_excludes_future(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await client.patch(path, json={"settings": {"search_mode": "keyword"}})
    await upload(client, path, "Token expires after 15 minutes.")
    chat = (await client.post(f"{path}/conversations")).json()
    messages = f"/conversations/{chat['id']}/messages"
    model = StubLLM(connection, "Token expires after 15 minutes. [1]")
    install(app, model)
    for i in range(25):
        body = {"question": f"Token {i}? " + "details " * 120}
        response = await client.post(messages, json=body)
        assert response.json()["status"] == "answered", response.text
    page = (await client.get(messages)).json()
    assert page["total"] == 50 and len(model.prompts) == 25
    budget = app.state.settings.token_budget
    assert all(
        estimate_tokens(prompt) + budget.system + budget.answer <= budget.total
        for prompt in model.prompts
    )
    assert "<summary>" in model.prompts[-1] and "Token 23?" in model.prompts[-1]
    original = page["items"][1]["id"]
    assert (await client.post(f"/messages/{original}/regenerate")).status_code == 200
    assert model.prompts[-1] == model.prompts[0]


class SlowStream(LLMProvider):
    name = "slow"

    def __init__(self) -> None:
        self.closed = asyncio.Event()

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        try:
            yield TextDelta("Partial")
            await asyncio.Event().wait()
        finally:
            self.closed.set()


async def test_disconnect_cancels_provider_and_releases_pool(
    concurrent_app: FastAPI,
    concurrent_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client = concurrent_app, concurrent_client
    user = await sign_up(client)
    client.headers.update(user.headers)
    path = await create_workspace(client, user)
    document = await upload(client, path, "Access token")
    chat = (await client.post(f"{path}/conversations")).json()
    messages = f"/conversations/{chat['id']}/messages"
    provider = SlowStream()
    install(app, provider)
    pool = app.state.session_factory.kw["bind"].pool
    monkeypatch.setattr("app.api.streaming.HEARTBEAT_SECONDS", 0.05)
    disconnect = asyncio.Event()
    request = json.dumps({"question": "Access token?"}).encode()
    got_token = False

    async def receive() -> ASGIMessage:
        nonlocal request
        if request:
            body, request = request, b""
            return {"type": "http.request", "body": body}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(event: ASGIMessage) -> None:
        nonlocal got_token
        if b"event: token" in event.get("body", b""):
            got_token = True
        if got_token and event.get("body", b"").startswith(b":"):
            assert pool.checkedout() == 0
            disconnect.set()

    scope = {
        "type": "http",
        "method": "POST",
        "path": f"/api/v1{messages}/stream",
        "query_string": b"",
        "asgi": {"spec_version": "2.4"},
        "headers": [
            (b"authorization", f"Bearer {user.access}".encode()),
            (b"content-type", b"application/json"),
        ],
    }
    async with asyncio.timeout(5):
        await app(scope, receive, send)
    assert disconnect.is_set() and provider.closed.is_set()
    assert pool.checkedout() == 0
    last = (await client.get(messages)).json()["items"][-1]
    assert last["status"] == "cancelled" and last["content"] == "Partial"
    await client.delete(f"/documents/{document}")
