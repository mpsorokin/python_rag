"""Cross the HTTP, broker and database boundaries with offline providers."""

import asyncio
import socket
from uuid import uuid4

import pytest
import uvicorn
from celery.contrib.testing.worker import start_worker
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import ApiSettings
from app.main import create_app
from app.workers.broker import create_celery
from tests.e2e.test_chat import events
from tests.integration.helpers import create_workspace, invite, sign_up, upload
from tests.integration.test_ask import StubLLM, install

pytestmark = pytest.mark.integration
TEXT = "Access tokens expire after 15 minutes."
QUESTION = {"question": "When do access tokens expire?"}


async def test_worker_to_live_stream(
    isolated_db: ApiSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.workers import celery_app

    # Never consume the development queue or let its workers see a test job.
    broker = create_celery(isolated_db)
    broker.conf.task_default_queue = f"test-{uuid4().hex}"
    monkeypatch.setattr(celery_app, "get_settings", lambda: isolated_db)
    monkeypatch.setattr("app.main.create_celery", lambda settings: broker)
    app = create_app(isolated_db)
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, ws="none"))
    with socket.socket() as sock, start_worker(broker, perform_ping_check=False):
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1"
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(30), AsyncClient(base_url=url, trust_env=False) as client:
                while not server.started:  # noqa: ASYNC110 - Uvicorn exposes a bool
                    await asyncio.sleep(0.02)
                owner = await sign_up(client)
                client.headers.update(owner.headers)
                path = await create_workspace(client, owner)
                try:
                    response = await client.post(
                        f"{path}/documents", files={"file": ("doc.txt", TEXT)}
                    )
                    assert response.status_code == 202
                    doc = response.json()["id"]
                    while True:
                        job = (
                            (await client.get(f"/documents/{doc}/status")).raise_for_status().json()
                        )
                        assert job["status"] != "failed", job
                        if job["searchable"]:
                            break
                        await asyncio.sleep(0.1)
                    async with client.stream("POST", f"{path}/ask/stream", json=QUESTION) as stream:
                        stream.raise_for_status()
                        lines = stream.aiter_lines()
                        assert await anext(lines) == "event: retrieval_started"
                        rest = [line async for line in lines]
                        assert "event: token" in rest and "event: completed" in rest
                        assert doc in rest[-2] and "15 minutes" in rest[-2]
                finally:
                    await client.delete(path)
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 10)


async def test_reindex_replaces_cached_citation(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    doc = await upload(client, path, TEXT)
    before = (await client.post(f"{path}/ask", json=QUESTION)).json()["sources"][0]
    assert (await client.post(f"/documents/{doc}/reindex")).status_code == 202
    status = (await client.get(f"/documents/{doc}/status")).json()
    assert status["version"] == 2 and status["searchable"]
    after = (await client.post(f"{path}/ask", json=QUESTION)).json()["sources"][0]
    assert after["document_id"] == doc and after["chunk_id"] != before["chunk_id"]


async def test_delete_keeps_only_the_historical_quote(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    doc = await upload(client, path, TEXT)
    chat = (await client.post(f"{path}/conversations")).json()
    messages = f"/conversations/{chat['id']}/messages"
    original = (await client.post(messages, json=QUESTION)).json()["sources"][0]
    assert (await client.delete(f"/documents/{doc}")).status_code == 204
    assert (await client.get(f"/documents/{doc}")).status_code == 404
    assert (await client.post(f"{path}/ask", json=QUESTION)).json()[
        "status"
    ] == "insufficient_context"
    quote = (await client.get(messages)).json()["items"][-1]["sources"][0]
    assert quote["excerpt"] == original["excerpt"]
    assert quote["document_id"] is None and quote["chunk_id"] is None


async def test_invite_and_revoke_viewer(client: AsyncClient) -> None:
    owner = await sign_up(client)
    viewer = await sign_up(client, "reader@example.com")
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    doc = await upload(client, path, TEXT)
    assert (await client.get(path, headers=viewer.headers)).status_code == 404
    await invite(client, path, owner, viewer, "viewer")
    url = f"{path}/ask"
    answer = await client.post(url, json=QUESTION, headers=viewer.headers)
    assert answer.json()["sources"][0]["document_id"] == doc
    assert (await client.delete(f"/documents/{doc}", headers=viewer.headers)).status_code == 403
    assert (await client.delete(f"{path}/members/{viewer.id}")).status_code == 204
    assert (await client.post(url, json=QUESTION, headers=viewer.headers)).status_code == 404


async def test_fallback_before_first_token(
    client: AsyncClient, app: FastAPI, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    doc = await upload(client, path, TEXT)
    primary = StubLLM(connection, None)
    backup = StubLLM(connection, "15 minutes [1].")
    backup.name = "backup"
    install(app, primary, backup)
    chat = (await client.post(f"{path}/conversations")).json()
    messages = f"/conversations/{chat['id']}/messages"
    stream = events(await client.post(f"{messages}/stream", json=QUESTION))
    assert len(primary.prompts) == 1 and primary.prompts == backup.prompts
    name, result = stream[-1]
    assert name == "completed" and result["sources"][0]["document_id"] == doc
    history = (await client.get(messages)).json()["items"]
    assert len(history) == 2 and history[-1]["content"] == "15 minutes [1]."
