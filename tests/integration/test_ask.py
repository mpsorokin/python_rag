import logging
from collections.abc import AsyncGenerator, Sequence
from decimal import Decimal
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
from app.rag.generation import LLMService
from tests.integration.helpers import create_workspace, invite, sign_up, upload

pytestmark = pytest.mark.integration


class StubLLM(LLMProvider):
    """Return a fixed reply and remember the prompt and the state of the request session."""

    name = "stub"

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
        self.prompts.append(messages[-1].content)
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
        "usage": {"input_tokens": 120, "output_tokens": 30},
    }
    assert "lunch" not in backup.prompts[0]
    assert not backup.held_connection
    assert backup.options[0].effort == "low"

    row = (await connection.execute(select(LLMUsage.__table__))).mappings().one()
    assert row["workspace_id"] == UUID(path.split("/")[-1])
    assert (row["operation"], row["model"]) == ("answer", "stub")
    assert (row["input_tokens"], row["output_tokens"]) == (120, 30)
    assert row["cost_usd"] == Decimal("0.0005")
    assert row["prompt_version"] == "answer-v1"

    events = {record.message: record.__dict__ for record in caplog.records}
    assert events["llm_fallback_used"]["failed_models"] == ["stub"]
    completed = events["rag_completed"]
    assert completed["invalid_citation_ratio"] == 0.5
    assert set(completed["timings_ms"]) == {"retrieval", "context", "generation", "verification"}
    assert "token TTL" not in str(completed)

    outsider = await sign_up(client, "outsider@example.com")
    denied = await client.post(f"{path}/ask", json=question, headers=outsider.headers)
    assert denied.status_code == 404
    too_long = await client.post(f"{path}/ask", json={"question": "word " * 2_000})
    assert (too_long.status_code, too_long.json()["error"]["code"]) == (422, "question_too_long")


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
