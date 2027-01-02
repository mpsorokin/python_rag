"""Companies that may not receive workspace data get no request at all, decision D18."""

from collections.abc import AsyncGenerator, Sequence
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr

from app.modules.workspaces.recipients import recipient_policy
from app.providers.llm.base import GenerationOptions, Message, StreamEvent
from app.providers.llm.errors import LLMAccountError
from app.providers.llm.fallback import FallbackLLMProvider
from app.rag.embeddings import create_embeddings
from app.rag.generation import LLMService
from app.rag.ingestion import IngestionService
from tests.integration.helpers import SpyLLM, create_workspace, sign_up, upload

pytestmark = pytest.mark.integration


class Vendor(SpyLLM):
    def __init__(self, vendor: str, *, broken: bool = False) -> None:
        super().__init__(name=vendor)
        self.vendor = vendor
        self._broken = broken

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        async for event in super().stream(messages, options):
            if self._broken:
                raise LLMAccountError
            yield event


async def test_fallback_needs_the_consent_of_the_owner(app: FastAPI, client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Some text about limits")
    primary, backup = Vendor("minimax", broken=True), Vendor("openai")
    app.state.llm = LLMService(
        FallbackLLMProvider([primary, backup], attempts=1),
        AsyncMock(),
        policy=recipient_policy(app.state.session_factory),
    )
    question = {"question": "What about limits?"}

    async def ask(recipients: list[str]) -> httpx.Response:
        changed = await client.patch(path, json={"data_recipients": recipients})
        assert changed.json()["data_recipients"] == recipients
        return await client.post(f"{path}/ask", json=question)

    refused = await ask(["minimax"])
    assert refused.status_code == 503 and len(primary.sent) == 1
    assert refused.json()["error"]["code"] == "llm_account_error"
    nobody = await ask([])
    assert nobody.status_code == 409 and len(primary.sent) == 1
    assert nobody.json()["error"]["code"] == "recipient_not_allowed"
    assert not backup.sent
    assert (await ask(["minimax", "openai"])).status_code == 200
    assert len(backup.sent) == 1


async def test_indexing_and_search_ask_before_sending(app: FastAPI, client: AsyncClient) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        body = {
            "model": "text-embedding-3-small",
            "data": [{"index": 0, "embedding": [1.0] * 1024}],
            "usage": {"total_tokens": 1},
        }
        return httpx.Response(200, json=body)

    settings = app.state.settings = app.state.settings.model_copy(
        update={"embedding_provider": "openai", "openai_api_key": SecretStr("mock")}
    )
    sessions = app.state.session_factory
    async with AsyncClient(transport=httpx.MockTransport(respond)) as http:
        app.state.embeddings = create_embeddings(settings, http, sessions)
        app.state.ingestion = IngestionService(sessions, app.state.storage, app.state.embeddings)
        owner = await sign_up(client)
        client.headers.update(owner.headers)
        path = await create_workspace(client, owner)
        # A new workspace allows the providers that are configured at that moment.
        assert (await client.get(path)).json()["data_recipients"] == ["openai"]
        settings_patch = {"search_mode": "vector"}
        await client.patch(path, json={"data_recipients": [], "settings": settings_patch})
        response = await client.post(f"{path}/documents", files={"file": ("a.txt", b"private")})
        url = f"/documents/{response.json()['id']}"
        status = (await client.get(f"{url}/status")).json()
        assert status["status"] == "failed"
        assert status["error"]["code"] == "recipient_not_allowed"
        search = await client.post(f"{path}/search", json={"query": "private"})
        assert search.status_code == 409 and not requests

        await client.patch(path, json={"data_recipients": ["openai"]})
        assert (await client.post(f"{url}/reindex")).status_code == 202
        assert (await client.get(f"{url}/status")).json()["status"] == "ready"
        assert len(requests) == 1


async def test_only_known_providers_can_be_allowed(client: AsyncClient) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    body = {"name": "Docs", "data_recipients": ["unknown"]}
    assert (await client.post("/workspaces", json=body)).status_code == 422
    body["data_recipients"] = ["voyage", "minimax", "minimax"]
    created = await client.post("/workspaces", json=body)
    assert created.json()["data_recipients"] == ["minimax", "voyage"]
