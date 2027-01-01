from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.providers.cache import keys
from app.providers.cache.redis import create_redis
from app.rag.evaluation import load_questions
from tests.integration.helpers import create_workspace, invite, sign_up, upload

pytestmark = pytest.mark.integration


async def test_mini_dataset_cold_and_warm_results_match(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    dataset = Path("datasets/eval/mini")
    for file in sorted((dataset / "corpus").glob("*.md")):
        await upload(client, path, file.read_text(encoding="utf-8"), file.name)
    for item in load_questions(dataset / "questions.jsonl"):
        body = {"query": item.question}
        cold = (await client.post(f"{path}/retrieve", json=body)).json()
        warm = (await client.post(f"{path}/retrieve", json=body)).json()
        assert cold["items"] and cold["items"] == warm["items"], item.id
        assert cold["timings_ms"]["embedding"] > 0
        assert warm["timings_ms"]["embedding"] == 0


async def test_cached_results_follow_publication_settings_and_deletion(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    workspace = UUID(path.split("/")[-1])
    doc = await upload(client, path, "changing")
    body = {"query": "unchanged query"}
    provider = app.state.embeddings.provider
    embed = AsyncMock(wraps=provider.embed_query)
    monkeypatch.setattr(provider, "embed_query", embed)
    writes = AsyncMock(wraps=app.state.cache.set)
    monkeypatch.setattr(app.state.cache, "set", writes)

    first = (await client.post(f"{path}/retrieve", json=body)).json()
    assert first["items"][0]["document_id"] == doc
    hit = (await client.post(f"{path}/retrieve", json=body)).json()
    assert hit["items"] == first["items"]
    assert hit["timings_ms"]["embedding"] == 0
    assert (await client.post(f"/documents/{doc}/reindex")).status_code == 202
    second = (await client.post(f"{path}/retrieve", json=body)).json()
    assert second["items"][0]["chunk_id"] != first["items"][0]["chunk_id"]
    await client.patch(path, json={"settings": {"retrieval_top_k": 8}})
    assert (await client.post(f"{path}/retrieve", json=body)).json()["top_k"] == 8
    assert (await client.delete(f"/documents/{doc}")).status_code == 204
    assert (await client.post(f"{path}/retrieve", json=body)).json()["items"] == []
    embed.assert_awaited_once()

    written = [call.args[0] for call in writes.await_args_list]
    assert all(body["query"] not in key for key in written)
    assert keys.workspace_settings(workspace, 0) in written
    assert keys.workspace_settings(workspace, 1) in written
    results = [key for key in written if key.startswith("ret:")]
    assert [key.split(":")[2] for key in results] == ["1", "2", "2", "3"]
    query_key = keys.embedding(workspace, provider.model_name, 1024, body["query"], query=True)
    async with create_redis(app.state.settings) as redis:
        assert 0 < await redis.ttl(query_key) <= 86400
        assert 0 < await redis.ttl(results[0]) <= 300
        assert 0 < await redis.ttl(keys.workspace_settings(workspace, 1)) <= 300


async def test_revoked_member_is_denied_before_cache_read(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(client)
    viewer = await sign_up(client, "viewer@example.com")
    path = await create_workspace(client, owner)
    await invite(client, path, owner, viewer, "viewer")
    client.headers.update(owner.headers)
    await upload(client, path, "secret")
    query = {"query": "secret"}
    warm = await client.post(f"{path}/search", headers=viewer.headers, json=query)
    assert warm.json()["items"]
    assert (await client.delete(f"{path}/members/{viewer.id}")).status_code == 204
    read = AsyncMock(side_effect=AssertionError)
    monkeypatch.setattr(app.state.cache, "get", read)
    denied = await client.post(f"{path}/search", headers=viewer.headers, json=query)
    assert denied.status_code == 404
    read.assert_not_awaited()


async def test_redis_outage_bypasses_cache_and_progress(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    unavailable = AsyncMock(side_effect=RedisConnectionError("offline"))
    monkeypatch.setattr(Redis, "execute_command", unavailable)
    doc = await upload(client, path, "no cache")
    provider = app.state.embeddings.provider
    embed = AsyncMock(wraps=provider.embed_query)
    monkeypatch.setattr(provider, "embed_query", embed)
    for _ in range(2):
        response = await client.post(f"{path}/search", json={"query": "no cache"})
        assert response.json()["items"][0]["document_id"] == doc
    assert embed.await_count == 2
    assert unavailable.await_count >= 1
