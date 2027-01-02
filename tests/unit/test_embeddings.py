import asyncio
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.providers.embeddings.base import EmbeddingBatch, EmbeddingError
from app.providers.embeddings.cache import MemoryEmbeddingCache
from app.providers.embeddings.providers import (
    FakeEmbeddingProvider,
    OpenAIEmbeddingProvider,
    VoyageEmbeddingProvider,
    create_provider,
)
from app.rag.embeddings import EmbeddingInputError, EmbeddingService


class RecordingProvider(FakeEmbeddingProvider):
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.active = self.peak = 0

    async def embed_documents(self, texts: list[str]) -> EmbeddingBatch:
        self.calls.append(texts)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            # Give later requests a chance to finish first.
            await asyncio.sleep(0.01 if texts[0] == "one" else 0)
            return await super().embed_documents(texts)
        finally:
            self.active -= 1


async def test_batch_size_and_tokens_and_deduplication() -> None:
    provider = RecordingProvider()
    provider.max_batch = 2
    service = EmbeddingService(provider, MemoryEmbeddingCache(), AsyncMock(), batch_tokens=3)
    texts = ["one", "two", "three", "four five six", "two"]
    vectors = await service.embed_documents(uuid4(), texts)
    assert provider.calls == [["one", "two"], ["three"], ["four five six"]]
    assert vectors == await FakeEmbeddingProvider().embed(texts)
    assert await service.embed_documents(uuid4(), []) == []
    with pytest.raises(EmbeddingInputError):
        await service.embed_documents(uuid4(), ["one two three four"])
    assert len(provider.calls) == 3


async def test_shared_concurrency_limit_and_result_order() -> None:
    provider = RecordingProvider()
    provider.max_batch = 1
    service = EmbeddingService(provider, MemoryEmbeddingCache(), AsyncMock(), concurrency=2)
    texts = ["one", "two", "three", "four"]
    first, second, query = await asyncio.gather(
        service.embed_documents(uuid4(), texts),
        service.embed_documents(uuid4(), texts[::-1]),
        service.embed_query(uuid4(), "one"),
    )
    assert provider.peak == 2
    assert first == await FakeEmbeddingProvider().embed(texts)
    assert first == second[::-1]
    assert query == first[0]


async def test_cache_scoped_by_workspace_kind_and_model() -> None:
    workspace = uuid4()
    provider = RecordingProvider()
    service = EmbeddingService(provider, MemoryEmbeddingCache(), AsyncMock())
    await service.embed_documents(workspace, ["a", "b"])
    await service.embed_documents(workspace, ["b", "c"])
    await service.embed_query(workspace, "b")
    await service.embed_query(workspace, "b")
    assert provider.calls == [["a", "b"], ["c"], ["b"]]
    await service.embed_query(uuid4(), "b")
    provider.model_name = "changed"
    await service.embed_query(workspace, "b")
    assert len(provider.calls) == 5


def response_for(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    data = [
        {"index": i, "embedding": [float(i + 1)] * 1024}
        for i in reversed(range(len(body["input"])))
    ]
    return httpx.Response(
        200, json={"data": data, "model": body["model"], "usage": {"total_tokens": 45}}
    )


@pytest.mark.parametrize("failure", [429, 500, 503, "network"])
async def test_transient_failure_retried_with_backoff(
    monkeypatch: pytest.MonkeyPatch, failure: int | str
) -> None:
    delays = AsyncMock()
    monkeypatch.setattr("app.rag.embeddings.asyncio.sleep", delays)
    calls = 0

    def request_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            if failure == "network":
                raise httpx.ConnectError("unavailable")
            headers = {"Retry-After": "2"} if failure == 429 else {}
            return httpx.Response(int(failure), headers=headers)
        return response_for(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(request_handler)) as http:
        record = AsyncMock()
        provider = OpenAIEmbeddingProvider(http, SecretStr("mock"))
        service = EmbeddingService(provider, MemoryEmbeddingCache(), record)
        assert len(await service.embed_query(uuid4(), "hi")) == 1024
        record.assert_awaited_once()
    assert calls == 3
    first, second = [call.args[0] for call in delays.await_args_list]
    if failure == 429:
        assert first == second == 2
    else:
        assert 0.25 <= first <= 0.5 <= second <= 0.75


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
async def test_permanent_error_never_retried(status: int) -> None:
    calls = 0

    def reject(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, text="sensitive data")

    async with httpx.AsyncClient(transport=httpx.MockTransport(reject)) as http:
        provider = OpenAIEmbeddingProvider(http, SecretStr("mock"))
        service = EmbeddingService(provider, MemoryEmbeddingCache(), AsyncMock())
        with pytest.raises(EmbeddingError) as error:
            await service.embed_query(uuid4(), "hello")
    assert "sensitive" not in str(error.value)
    assert calls == 1


async def test_timeout_cancels_attempt_and_releases_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.rag.embeddings.asyncio.sleep", AsyncMock())
    provider = FakeEmbeddingProvider()
    attempts = 0

    async def hang(text: str) -> EmbeddingBatch:
        nonlocal attempts
        attempts += 1
        await asyncio.Event().wait()
        raise AssertionError

    service = EmbeddingService(
        provider, MemoryEmbeddingCache(), AsyncMock(), timeout=0.01, concurrency=1
    )
    with monkeypatch.context() as patch:
        patch.setattr(provider, "embed_query", hang)
        with pytest.raises(EmbeddingError):
            await service.embed_query(uuid4(), "test")
    assert attempts == 3
    async with asyncio.timeout(1):
        assert len(await service.embed_query(uuid4(), "test")) == 1024


async def test_voyage_distinguishes_inputs_and_sorts_by_index(fake_settings: Settings) -> None:
    kinds = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.voyageai.com"
        body = json.loads(request.content)
        assert body["output_dimension"] == 1024
        assert body["truncation"] is False
        kinds.append(body["input_type"])
        return response_for(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        fake_settings.embedding_provider = "openai"
        assert isinstance(create_provider(fake_settings, http), OpenAIEmbeddingProvider)
        fake_settings.embedding_provider = "voyage"
        fake_settings.voyage_api_key = SecretStr("mock")
        provider = create_provider(fake_settings, http)
        assert isinstance(provider, VoyageEmbeddingProvider)
        assert await provider.embed(["one", "two"]) == [[1.0] * 1024, [2.0] * 1024]
        assert (await provider.embed_query("hello")).input_tokens == 45
        assert kinds == ["document", "query"]


async def test_local_embeddings_only_instruct_queries(fake_settings: Settings) -> None:
    inputs = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://orbita-embed:8080/v1/embeddings"
        body = json.loads(request.content)
        assert body["model"] == "Qwen3-Embedding-0.6B-Q8_0"
        inputs.extend(body["input"])
        return response_for(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        fake_settings.embedding_provider = "local"
        provider = create_provider(fake_settings, http)
        await provider.embed_documents(["policy"])
        await provider.embed_query("When?")
        assert inputs == [
            "policy",
            "Instruct: Retrieve company documents that answer the question\nQuery: When?",
        ]


async def test_no_silent_fallback_or_request_without_key() -> None:
    transport = httpx.MockTransport(AsyncMock(side_effect=AssertionError))
    async with httpx.AsyncClient(transport=transport) as http:
        provider = OpenAIEmbeddingProvider(http, SecretStr(""))
        with pytest.raises(EmbeddingError, match="API key"):
            await provider.embed_query("private text")


@pytest.mark.parametrize("problem", ["size", "index", "model", "zero"])
async def test_invalid_provider_response_rejected(problem: str) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        payload = response_for(request).json()
        item = payload["data"][0]
        if problem == "size":
            item["embedding"].pop()
        elif problem == "index":
            item["index"] = 0
        elif problem == "model":
            payload["model"] = "another-model"
        else:
            item["embedding"] = [0.0] * 1024
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        with pytest.raises(EmbeddingError):
            await OpenAIEmbeddingProvider(http, SecretStr("mock")).embed(["a", "b"])
