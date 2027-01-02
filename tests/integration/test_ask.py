import logging
from collections.abc import AsyncGenerator, Sequence
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.modules.usage.models import LLMUsage
from app.modules.usage.service import usage_recorder
from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    Message,
    StopReason,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TokenUsage,
)
from app.providers.llm.errors import LLMUnavailableError
from app.providers.llm.fallback import FallbackLLMProvider
from app.providers.recipients import LOCAL
from app.rag.generation import LLMService
from app.rag.reranking import LLMReranker
from app.rag.rewriting import LLMQueryRewriter
from tests.integration.helpers import create_workspace, invite, sign_up, upload

pytestmark = pytest.mark.integration


class StubLLM(LLMProvider):
    """Return a fixed reply and remember the prompt and the state of the request session."""

    name = "stub"
    vendor = LOCAL

    def __init__(
        self,
        connection: AsyncConnection,
        text: str | None,
        stop_reason: StopReason = StopReason.END,
    ) -> None:
        self.prompts: list[str] = []
        self.options: list[GenerationOptions] = []
        self.held_connection = False
        self._connection = connection
        self._text = text
        self._stop_reason = stop_reason

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        self.prompts.append(next(item.content for item in messages if item.role == "user"))
        self.options.append(options)
        # In tests a session holds a savepoint for as long as it would hold a connection.
        self.held_connection |= self._connection.in_nested_transaction()
        if self._text is None:
            raise LLMUnavailableError
        yield TextDelta(self._text)
        yield StreamEnd(TokenUsage(120, 30, 100), self.name, self._stop_reason, Decimal("0.0005"))


def install(app: FastAPI, *providers: LLMProvider) -> None:
    provider = FallbackLLMProvider(providers, attempts=1)
    app.state.llm = LLMService(provider, usage_recorder(app.state.session_factory))


async def test_ask_verifies_citations_and_records_usage(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection, caplog: pytest.LogCaptureFixture
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    document = await upload(client, path, "# Tokens\n\nAccess token TTL is 15 minutes.", "auth.md")
    await upload(client, path, "Unrelated text about lunch")
    viewer = await sign_up(client, "viewer@example.com")
    await invite(client, path, owner, viewer, "viewer")
    client.headers.update(viewer.headers)

    down = StubLLM(connection, None)
    backup = StubLLM(connection, "15 minutes [1], really [7].")
    install(app, down, backup)
    filters = {"document_ids": [document]}
    question = {"question": "What is the access token TTL?", "filters": filters}
    caplog.set_level(logging.INFO, logger="app")
    response = await client.post(f"{path}/ask", json=question)
    assert response.status_code == 200, response.text
    body = response.json()
    (chunk,) = (await client.get(f"/documents/{document}/chunks")).json()["items"]
    assert body.pop("latency_ms") >= 0
    assert body == {
        "answer": "15 minutes [1], really.",
        "status": "answered",
        "sources": [
            {
                "source_id": 1,
                "document_id": document,
                "filename": "auth.md",
                "section": "Tokens",
                "page": None,
                "chunk_id": chunk["id"],
                "excerpt": chunk["content"],
            }
        ],
        "degraded": [],
        "usage": {"input_tokens": 120, "output_tokens": 30},
    }
    assert "lunch" not in backup.prompts[0]
    assert not backup.held_connection
    assert backup.options[0].effort == "medium"

    row = (await connection.execute(select(LLMUsage.__table__))).mappings().one()
    assert row["workspace_id"] == UUID(path.split("/")[-1])
    assert (row["operation"], row["model"]) == ("answer", "stub")
    assert (row["input_tokens"], row["output_tokens"]) == (120, 30)
    assert row["cost_usd"] == Decimal("0.0005")
    assert row["prompt_version"] == "answer-v2"

    events = {record.message: record.__dict__ for record in caplog.records}
    assert events["llm_fallback_used"]["failed_models"] == ["stub"]
    completed = events["rag_pipeline_completed"]
    assert completed["invalid_citation_ratio"] == 0.5
    assert (completed["status"], completed["answer_status"]) == ("success", "answered")
    assert (completed["retrieved_chunks"], completed["selected_chunks"]) == (1, 1)
    assert (completed["input_tokens"], completed["output_tokens"]) == (120, 30)
    for stage in ("embedding", "retrieval", "reranking", "generation", "total"):
        assert completed[f"{stage}_ms"] >= 0
    assert "token TTL" not in str(completed)

    outsider = await sign_up(client, "outsider@example.com")
    denied = await client.post(f"{path}/ask", json=question, headers=outsider.headers)
    assert denied.status_code == 404
    too_long = await client.post(f"{path}/ask", json={"question": "word " * 2_000})
    assert (too_long.status_code, too_long.json()["error"]["code"]) == (422, "question_too_long")


async def test_explicit_single_file_uses_a_scoped_prompt(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    document = await upload(client, path, "Токен действует 15 минут.", "access.md")
    await upload(client, path, "Пароль действует 90 дней.", "password.md")
    model = StubLLM(connection, "Токен действует 15 минут [1].")
    install(app, model)
    question = "Сколько действуют токен и пароль?"
    for filters in ({"document_ids": [document]}, {}):
        response = await client.post(f"{path}/ask", json={"question": question, "filters": filters})
        assert response.status_code == 200
        assert response.json()["status"] == "answered"
    assert "90 дней" not in model.prompts[0]
    assert "90 дней" in model.prompts[1]
    versions = await connection.scalars(
        select(LLMUsage.prompt_version).where(LLMUsage.operation == "answer")
    )
    assert set(versions) == {"answer-v2-excerpts", "answer-v2-cyrillic-evidence"}


async def test_ask_withholds_what_it_cannot_verify(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    question = {"question": "Какой срок действия токена?"}

    async def ask(text: str | None, stop: StopReason = StopReason.END) -> tuple[str, str, int]:
        stub = StubLLM(connection, text, stop)
        install(app, stub)
        response = await client.post(f"{path}/ask", json=question)
        assert response.status_code == 200, response.text
        body = response.json()
        assert len(stub.prompts) == (1 if uploaded else 0)
        return body["status"], body["answer"], len(body["sources"])

    default = "В документах недостаточно информации для ответа на этот вопрос."
    uploaded = False
    assert await ask("never called [1]") == ("insufficient_context", default, 0)
    await upload(client, path, "Срок действия токена 15 минут.")
    uploaded = True
    refusal = "INSUFFICIENT_CONTEXT Срок не указан [1]."
    assert await ask(refusal) == ("insufficient_context", "Срок не указан.", 0)
    assert await ask("15 минут.") == ("insufficient_context", default, 0)
    assert await ask("15 минут [4].") == ("insufficient_context", default, 0)
    cut = await ask("15 минут [1]. Кроме", StopReason.MAX_TOKENS)
    assert cut == ("incomplete", "15 минут [1]. Кроме", 1)
    await client.patch(path, json={"settings": {"citations_required": False}})
    assert await ask("15 минут.") == ("answered", "15 минут.", 0)

    install(app, StubLLM(connection, None))
    response = await client.post(f"{path}/ask", json=question)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "llm_unavailable")
    install(app, StubLLM(connection, "", StopReason.MAX_TOKENS))
    response = await client.post(f"{path}/ask", json=question)
    assert (response.status_code, response.json()["error"]["code"]) == (502, "llm_incomplete")


async def test_ask_survives_failures_of_optional_stages(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Access token TTL is 15 minutes.", "auth.txt")
    await upload(client, path, "Refresh token TTL is 30 days.", "refresh.txt")
    await client.patch(path, json={"settings": {"query_rewriting_enabled": True}})
    record = usage_recorder(app.state.session_factory)

    def utility(text: str | None) -> tuple[StubLLM, LLMService]:
        stub = StubLLM(connection, text)
        return stub, LLMService(FallbackLLMProvider([stub], attempts=1), record)

    question = "What is the refresh token TTL?"
    answer = StubLLM(connection, "30 days [1].")
    install(app, answer)
    writes = AsyncMock(wraps=app.state.cache.set)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(app.state.cache, "set", writes)
        app.state.rewriter = LLMQueryRewriter(utility(None)[1], "low")
        app.state.reranker = LLMReranker(utility("not JSON")[1], "low")
        response = await client.post(f"{path}/ask", json={"question": question})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "answered"
    assert response.json()["degraded"] == ["rewriting", "reranking"]
    # A degraded result must not outlive the failure.
    (ttl,) = [call.args[2] for call in writes.await_args_list if call.args[0].startswith("ret:")]
    assert ttl == 10

    # The search uses the rewritten query, the reranker and the answer see the question.
    rewriting, rewriter = utility('{"query": "refresh token lifetime"}')
    reranking, reranker = utility('```json\n{"ranking": [2, 2, 99]}\n```')
    app.state.rewriter = LLMQueryRewriter(rewriter, "low")
    app.state.reranker = LLMReranker(reranker, "low")
    body = {"query": question + " "}
    await client.patch(path, json={"settings": {"retrieval_top_k": 10}})
    result = (await client.post(f"{path}/retrieve", json=body)).json()
    assert result["degraded"] == []
    assert result["rewritten_query"] == "refresh token lifetime TTL"
    assert [hit["ranks"]["fused"] for hit in result["items"]] == [2, 1]
    assert [hit["ranks"]["reranked"] for hit in result["items"]] == [1, 2]
    assert question in reranking.prompts[0] and "lifetime" not in reranking.prompts[0]
    assert question in answer.prompts[0]
    assert not rewriting.held_connection and not reranking.held_connection
    operations = set(await connection.scalars(select(LLMUsage.operation)))
    assert operations == {"answer", "rerank", "rewrite"}
