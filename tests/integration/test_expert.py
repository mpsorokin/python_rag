from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.providers.embeddings.base import EmbeddingBatch
from app.rag.generation import LLMService
from tests.integration.helpers import SpyLLM, create_workspace, invite, sign_up, upload

pytestmark = pytest.mark.integration


async def test_exploration_and_read_only_aggregates(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    other = await create_workspace(client, owner)
    await upload(client, other, "LANTERN maps to PRIVATE")
    await upload(client, path, "ATLAS uses LANTERN", "atlas.txt")
    await upload(client, path, "LANTERN connects to PIER-7", "pier.txt")
    settings = {
        "adaptive_retrieval": True,
        "agentic_retrieval": True,
        "graph_retrieval": True,
        "reranking_enabled": False,
    }
    assert (await client.patch(path, json={"settings": settings})).status_code == 200
    found = (await client.post(f"{path}/retrieve", json={"query": "ATLAS"})).json()
    assert found["search_mode"] == "keyword"
    assert found["strategy_steps"] == ["keyword_probe", "exact_identifiers", "graph"]
    assert found["top_k"] == 5
    assert {edge["target"] for edge in found["graph"]} == {"LANTERN", "PIER-7"}
    assert found["additional_queries"] == ["LANTERN"]
    restricted = (
        await client.post(
            f"{path}/retrieve",
            json={"query": "ATLAS", "top_k": 8, "filters": {"filename": "atlas.txt"}},
        )
    ).json()
    assert restricted["top_k"] == 8
    assert len(restricted["items"]) == 1
    fallback = (await client.post(f"{path}/retrieve", json={"query": "OTHER-123"})).json()
    assert fallback["search_mode"] == "hybrid"
    assert "insufficient_identifiers" in fallback["strategy_steps"]
    for query in ("Сколько документов по форматам?", "How many chunks?"):
        result = await client.post(f"{path}/sql", json={"question": query})
        assert result.json()["by_format"] == {"txt": 2}
    assert (
        await client.post(f"{path}/sql", json={"question": "count tokens; DELETE"})
    ).status_code == 400
    stranger = await sign_up(client, "other@example.com")
    assert (
        await client.post(
            f"{path}/sql", headers=stranger.headers, json={"question": "count tokens"}
        )
    ).status_code == 404


async def test_guarded_cache_and_routing(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Tokens expire after 15 minutes.")
    viewer = await sign_up(client, "viewer@example.com")
    await invite(client, path, owner, viewer, "viewer")
    await client.patch(path, json={"settings": {"semantic_cache_enabled": True}})
    # Even identical embeddings do not authorize reuse across users, negations or numbers.
    monkeypatch.setattr(
        app.state.embeddings.provider,
        "embed_query",
        AsyncMock(return_value=EmbeddingBatch([[1.0] * 1024], None)),
    )
    complex_llm = SpyLLM("Complex [1]", name="routed")
    app.state.settings = app.state.settings.model_copy(update={"llm_complex_model": "routed"})
    app.state.complex_llm = LLMService(complex_llm, AsyncMock())

    async def usage(query: str, *, other: bool = False) -> int:
        response = await client.post(
            f"{path}/ask",
            json={"question": query},
            headers=viewer.headers if other else owner.headers,
        )
        assert response.status_code == 200
        return int(response.json()["usage"]["input_tokens"])

    assert await usage("Tokens expire after 15 minutes?") > 0
    assert await usage("Please Tokens expire after 15 minutes?") == 0
    assert await usage("Please Tokens expire after 15 minutes?", other=True) > 0
    assert await usage("Tokens expire after 16 minutes?") > 0
    assert await usage("Tokens do not expire after 15 minutes?") > 0
    assert not complex_llm.sent
    assert await usage("Compare access and refresh tokens") > 0
    assert len(complex_llm.sent) == 1


async def test_review_affects_only_private_history(client: AsyncClient, app: FastAPI) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Tokens expire after 15 minutes.")
    viewer = await sign_up(client, "viewer@example.com")
    await invite(client, path, owner, viewer, "viewer")
    chat = (await client.post(f"{path}/conversations")).json()
    path = f"/conversations/{chat['id']}/messages"
    original = (await client.post(path, json={"question": "Tokens?"})).json()
    review = f"/messages/{original['message_id']}/review"
    body = {"correction": "Human correction [1]"}
    assert (await client.post(review, headers=viewer.headers, json=body)).status_code == 404
    assert (await client.post(review, json={"correction": "wrong [99]"})).status_code == 400
    assert (await client.post(review, json=body)).status_code == 200
    message = (await client.get(path)).json()["items"][1]
    assert message["content"] == original["answer"]
    assert message["reviewed_content"] == body["correction"] and message["reviewed_at"]
    spy = SpyLLM()
    app.state.llm = LLMService(spy, AsyncMock())
    await client.post(path, json={"question": "Tokens?"})
    assert "Human correction" in spy.sent[0]
