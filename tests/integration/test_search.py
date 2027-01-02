import json
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.modules.documents.models import Document, DocumentChunk
from app.modules.usage.models import LLMUsage
from app.modules.workspaces.models import Workspace
from app.providers.embeddings.base import EmbeddingError
from app.providers.embeddings.providers import FakeEmbeddingProvider
from app.rag.embeddings import create_embeddings
from app.rag.ingestion import IngestionService
from app.rag.reindex import reindex_workspace
from tests.files import make_pdf
from tests.integration.helpers import create_workspace, invite, sign_up, upload

pytestmark = pytest.mark.integration


@pytest.fixture
async def path(client: AsyncClient) -> str:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    return await create_workspace(client, owner)


async def search(client: AsyncClient, path: str, query: str, **args: Any) -> list[dict[str, Any]]:
    response = await client.post(f"{path}/search", json={"query": query, **args})
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


async def test_search_viewer_filters_and_diagnostics(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    first = await upload(client, path, "# Guide\n\nReset password", "guide.md")
    second = await upload(client, path, "Установка PostgreSQL")
    other = await create_workspace(client, owner)
    foreign = await upload(client, other, "Установка PostgreSQL")
    viewer = await sign_up(client, "viewer@example.com")
    await invite(client, path, owner, viewer, "viewer")
    client.headers.update(viewer.headers)

    query = "Установка PostgreSQL"
    hits = await search(client, path, query)
    assert [item["document_id"] for item in hits] == [second, first]
    # First in both searches, so the score is 1 / (60 + 1) twice.
    assert hits[0]["score"] == pytest.approx(2 / 61)
    assert hits[0]["ranks"] == {"vector": 1, "keyword": 1, "fused": 1, "reranked": 1}
    assert hits[1]["ranks"] == {"vector": 2, "keyword": None, "fused": 2, "reranked": 2}
    assert [item["rank"] for item in hits] == [1, 2]
    assert hits[0]["content"] == query and "embedding" not in hits[0]
    assert await search(client, path, query, filters={"document_ids": [foreign]}) == []
    filtered = await search(client, path, query, filters={"section_title": "Guide"})
    assert [item["filename"] for item in filtered] == ["guide.md"]
    assert await search(client, path, query, filters={"metadata": {"missing": 1}}) == []
    response = await client.post(f"{path}/retrieve", json={"query": query, "top_k": 1})
    diagnostics = response.json()
    assert diagnostics["items"] == hits[:1]
    assert (diagnostics["search_mode"], diagnostics["rewritten_query"]) == ("hybrid", None)
    assert diagnostics["embedding_model"] == "fake-shake256"
    assert diagnostics["top_k"] == 1
    assert diagnostics["timings_ms"]["total"] >= diagnostics["timings_ms"]["retrieval"] > 0
    for route in ("search", "retrieve"):
        denied = await client.post(f"{other}/{route}", json={"query": query})
        assert denied.status_code == 404
    for invalid in (
        {"query": " "},
        {"query": query, "top_k": 101},
        {"query": query, "filters": {"workspace_id": foreign}},
        {"query": query, "filters": {"metadata": {"source": "a\x00b"}}},
    ):
        assert (await client.post(f"{path}/search", json=invalid)).status_code == 422


async def test_lab_options_are_scoped_to_one_retrieval(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "rotate JWT")
    await upload(client, path, "password")
    query = {"query": "JWT"}
    options = {"search_mode": "keyword", "reranking_enabled": False}
    request = {**query, "options": options}
    original = (await client.get(path)).json()
    for mode in ("keyword", "vector", "keyword"):
        options["search_mode"] = mode
        result = (await client.post(f"{path}/retrieve", json=request)).raise_for_status().json()
        assert result["search_mode"] == mode
        assert len(result["items"]) == (1 if mode == "keyword" else 2)
        assert result["items"][0]["ranks"]["reranked"] is None
    assert (await client.get(path)).json() == original
    assert (await client.post(f"{path}/retrieve", json=query)).json()["search_mode"] == "hybrid"
    assert (await client.post(f"{path}/search", json=request)).status_code == 422
    assert (
        await client.post(f"{path}/retrieve", json={**query, "options": {"x": 1}})
    ).status_code == 422
    viewer = await sign_up(client, "viewer@example.com")
    await invite(client, path, owner, viewer, "viewer")
    client.headers.update(viewer.headers)
    assert (await client.post(f"{path}/retrieve", json=request)).status_code == 403
    assert (await client.post(f"{path}/retrieve", json=query)).status_code == 200


async def test_keyword_search_finds_exact_identifiers_in_own_workspace(
    client: AsyncClient, path: str
) -> None:
    assert (
        await client.patch(
            path, json={"settings": {"search_mode": "keyword", "reranking_enabled": False}}
        )
    ).status_code == 200
    documents = {
        name: await upload(client, path, text, f"{name}.txt")
        for name, text in {
            "4012": "Код ORB-4012: токен выпущен для другого сервиса.",
            "4091": "Код ORB-4091: запись изменена другим запросом.",
            "all": "Call fetch_catalog_all() to read every product.",
            "one": "Call fetch_catalog() to read one page of products.",
        }.items()
    }

    async def found(query: str, **args: Any) -> list[str]:
        names = {value: key for key, value in documents.items()}
        return [names[hit["document_id"]] for hit in await search(client, path, query, **args)]

    assert await found("ORB-4091") == ["4091"]
    # "all" is a stop word, but the exact name still wins.
    assert await found("fetch_catalog_all") == ["all", "one"]
    assert await found("What is fetch_catalog_all for?") == ["all", "one"]
    # No chunk has all the words, so any of them is enough. Parts of a code still go together.
    assert await found("Почему сервер вернул ORB-4091?") == ["4091"]
    # Word forms match in both languages. A dash is not an exclusion.
    assert await found("токены сервисов") == ["4012"]
    assert set(await found("reading - product")) == {"all", "one"}
    assert await found("product -every") == ["one"]
    for harmless in ("и в на", "the", "'; & | ! <-> :*", '"', "a\x00b"):
        assert await found(harmless) == []
    assert await found("ORB-4091", filters={"filename": "4012.txt"}) == []

    response = await client.post(f"{path}/retrieve", json={"query": "ORB-4091"})
    body = response.json()
    assert body["items"][0]["ranks"]["keyword"] == 1
    assert body["timings_ms"]["embedding"] == 0

    stranger = await sign_up(client, "stranger@example.com")
    client.headers.update(stranger.headers)
    other = await create_workspace(client, stranger)
    for mode in ("keyword", "hybrid"):
        await client.patch(other, json={"settings": {"search_mode": mode}})
        assert await search(client, other, "ORB-4091") == []
    denied = await client.post(f"{path}/search", json={"query": "ORB-4091"})
    assert denied.status_code == 404


async def test_filter_includes_pages_inside_a_chunk(client: AsyncClient, path: str) -> None:
    pdf = make_pdf([[(300, "Page one")], [(300, "Page two")]])
    response = await client.post(f"{path}/documents", files={"file": ("manual.pdf", pdf)})
    assert response.status_code == 202
    filters = {"filename": "manual.pdf", "page_number": 2, "metadata": {"page_end": 2}}
    (hit,) = await search(client, path, "two", filters=filters)
    assert hit["page_number"] == 1
    assert await search(client, path, "two", filters={**filters, "page_number": 3}) == []


async def test_only_current_version_with_matching_model(
    client: AsyncClient, path: str, connection: AsyncConnection
) -> None:
    doc_id = await upload(client, path, "visible")
    old_version = await connection.scalar(select(Document.current_version_id))
    assert (await client.post(f"/documents/{doc_id}/reindex")).status_code == 202
    current = await connection.scalar(select(Document.current_version_id))
    workspace_id = UUID(path.split("/")[-1])
    vector = (await FakeEmbeddingProvider().embed(["hidden"]))[0]
    # Simulate old rows awaiting cleanup and a second model of identical dimensionality.
    for version_id, model in ((old_version, "fake-shake256"), (current, "voyage-4")):
        await connection.execute(
            insert(DocumentChunk).values(
                workspace_id=workspace_id,
                document_id=UUID(doc_id),
                document_version_id=version_id,
                chunk_index=1,
                content="hidden",
                token_count=1,
                embedding=vector,
                embedding_model=model,
            )
        )
    hits = await search(client, path, "hidden")
    assert [hit["content"] for hit in hits] == ["visible"]
    assert (await client.delete(f"/documents/{doc_id}")).status_code == 204
    assert await search(client, path, "visible") == []


async def test_small_workspace_gets_full_top_k(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    big = await create_workspace(client, owner)
    big_doc = await upload(client, big, "popular")
    await connection.execute(
        text("""
            INSERT INTO document_chunks
                (id, workspace_id, document_id, document_version_id, chunk_index, content,
                 token_count, embedding, embedding_model)
            SELECT gen_random_uuid(), workspace_id, document_id, document_version_id, i,
                   content, token_count, embedding, embedding_model
            FROM document_chunks CROSS JOIN generate_series(1, 1000) AS i
            WHERE document_id = :doc
        """),
        {"doc": UUID(big_doc)},
    )
    small = await create_workspace(client, owner)
    await client.patch(small, json={"settings": {"retrieval_top_k": 5}})
    for i in range(6):
        await upload(client, small, f"small {i}")
    hits = await search(client, small, "popular")
    assert len(hits) == 5
    assert all(hit["content"].startswith("small ") for hit in hits)


async def test_model_switch_is_atomic(
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for label in ("one", "two"):
        await upload(client, path, label)
    before = await search(client, path, "one")
    workspace_id = UUID(path.split("/")[-1])
    service = app.state.embeddings
    monkeypatch.setattr(service.provider, "model_name", "new-test-model")
    assert (await client.post(f"{path}/search", json={"query": "one"})).status_code == 409
    switch = (app.state.session_factory, workspace_id, app.state.storage, service)
    calls = 0
    original = service.embed_documents

    async def fail_second(workspace_id: UUID, texts: list[str]) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise EmbeddingError("unavailable")
        return await original(workspace_id, texts)

    with monkeypatch.context() as patch:
        patch.setattr(service, "embed_documents", fail_second)
        with pytest.raises(EmbeddingError):
            await reindex_workspace(*switch)
        patch.setattr(service.provider, "model_name", "fake-shake256")
        assert await search(client, path, "one") == before
        assert (await client.get(path)).json()["index_version"] == 2
        assert await connection.scalar(select(func.count()).select_from(DocumentChunk)) == 2

    assert await reindex_workspace(*switch) == 2
    assert (await client.get(path)).json()["index_version"] == 3
    assert await connection.scalar(select(Workspace.embedding_model)) == "new-test-model"
    assert set(await connection.scalars(select(DocumentChunk.embedding_model))) == {
        "new-test-model"
    }
    after = await search(client, path, "one")
    assert len(after) == 2
    assert {h["chunk_id"] for h in before}.isdisjoint(h["chunk_id"] for h in after)


async def test_existing_unembedded_chunks_need_backfill(
    client: AsyncClient, path: str, connection: AsyncConnection, app: FastAPI
) -> None:
    doc = await upload(client, path, "legacy")
    await connection.execute(update(DocumentChunk).values(embedding=None, embedding_model=None))
    assert (await client.get(f"/documents/{doc}")).json()["searchable"] is False
    assert await search(client, path, "legacy") == []
    assert (await client.get(f"/documents/{doc}/chunks")).json()["total"] == 1
    await reindex_workspace(
        app.state.session_factory,
        UUID(path.split("/")[-1]),
        app.state.storage,
        app.state.embeddings,
    )
    assert len(await search(client, path, "legacy")) == 1


async def test_billing_uses_api_usage_and_cache(
    client: AsyncClient, app: FastAPI, connection: AsyncConnection
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["dimensions"] == 1024
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "data": [{"index": 0, "embedding": [1.0] * 1024}],
                "usage": {"total_tokens": 123},
            },
        )

    settings = app.state.settings.model_copy(
        update={"embedding_provider": "openai", "openai_api_key": SecretStr("mock")}
    )
    async with AsyncClient(transport=httpx.MockTransport(respond)) as http:
        embeddings = create_embeddings(settings, http, app.state.session_factory)
        app.state.settings = settings
        app.state.embeddings = embeddings
        app.state.ingestion = IngestionService(
            app.state.session_factory, app.state.storage, embeddings
        )
        owner = await sign_up(client)
        client.headers.update(owner.headers)
        path = await create_workspace(client, owner)
        await upload(client, path, "rotate access tokens")
        for _ in range(2):
            assert len(await search(client, path, "refresh credentials")) == 1
    rows = (await connection.execute(select(LLMUsage.__table__))).mappings().all()
    assert len(rows) == 2
    for row in rows:
        assert row["workspace_id"] == UUID(path.split("/")[-1])
        assert row["model"] == "text-embedding-3-small"
        assert row["operation"] == "embedding"
        assert row["input_tokens"] == 123 and row["output_tokens"] == 0
        assert row["cost_usd"] == Decimal("0.00000246")
