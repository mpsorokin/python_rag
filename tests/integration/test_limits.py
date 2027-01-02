import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Sequence
from time import monotonic
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import RateLimits, Settings
from app.core.logging import JsonFormatter
from app.providers.cache.redis import create_redis
from app.providers.limits import NoCapacityError, RateLimitedError, RequestLimiter, Rule, Throttle
from app.providers.llm.base import GenerationOptions, Message, StreamEvent
from app.rag.generation import LLMService
from tests.database import UNLIMITED
from tests.integration.helpers import PASSWORD, SpyLLM, create_workspace, sign_up, upload

pytestmark = pytest.mark.integration


def configure(app: FastAPI, **values: Any) -> None:
    app.state.settings = app.state.settings.model_copy(update=values)


def limits(**values: int) -> RateLimits:
    return UNLIMITED.model_copy(update=values)


async def test_rate_limits_by_address_account_user_and_workspace(
    app: FastAPI, client: AsyncClient
) -> None:
    owner = await sign_up(client, f"{uuid4().hex}@example.com")
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)

    configure(app, rate_limit=limits(login_email=3))
    wrong = {"email": owner.email, "password": "wrong-password"}
    statuses = [(await client.post("/auth/login", json=wrong)).status_code for _ in range(4)]
    assert statuses == [401, 401, 401, 429]
    other = {"email": f"{uuid4().hex}@example.com", "password": PASSWORD}
    assert (await client.post("/auth/login", json=other)).status_code == 401

    configure(app, rate_limit=limits(ask_user=2))
    question = {"question": "Anything?"}
    assert [
        (await client.post(f"{path}/{route}", json=question)).status_code
        for route in ("ask", "ask/stream", "ask")
    ] == [200, 200, 429]
    limited = await client.post(f"{path}/ask", json=question)
    assert limited.json()["error"]["code"] == "rate_limited"
    assert 1 <= int(limited.headers["Retry-After"]) <= 30
    # Cheap requests go on.
    assert (await client.get(path)).status_code == 200

    # An outsider must not use up the allowance of a workspace.
    configure(app, rate_limit=limits(ask_workspace=1))
    second = await create_workspace(client, owner, "Second")
    outsider = await sign_up(client, f"{uuid4().hex}@example.com")
    for _ in range(3):
        denied = await client.post(f"{second}/ask", json=question, headers=outsider.headers)
        assert denied.status_code == 404
    assert (await client.post(f"{second}/ask", json=question)).status_code == 200
    assert (await client.post(f"{second}/ask", json=question)).status_code == 429

    configure(app, rate_limit=limits(user=1))
    assert (await client.get("/auth/me", headers=outsider.headers)).status_code == 200
    assert (await client.get("/auth/me", headers=outsider.headers)).status_code == 429


async def test_rules_are_charged_together_or_not_at_all(db_settings: Settings) -> None:
    async with create_redis(db_settings) as redis:
        limiter = RequestLimiter(redis)
        wide, narrow = Rule("test_a", uuid4(), 3), Rule("test_b", uuid4(), 1)
        await limiter.check(wide, narrow)
        for _ in range(5):
            with pytest.raises(RateLimitedError) as error:
                await limiter.check(wide, narrow)
            assert 55 < error.value.retry_after <= 60
        await limiter.check(wide)
        await limiter.check(wide)
        with pytest.raises(RateLimitedError) as error:
            await limiter.check(wide)
        assert 15 < error.value.retry_after <= 20


class Paused(SpyLLM):
    def __init__(self) -> None:
        super().__init__()
        self.started, self.resume = asyncio.Event(), asyncio.Event()

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        self.started.set()
        await self.resume.wait()
        async for event in super().stream(messages, options):
            yield event


@pytest.mark.parametrize("route", ["ask", "ask/stream"])
async def test_slot_is_held_until_the_answer_ends(
    concurrent_app: FastAPI, concurrent_client: AsyncClient, route: str
) -> None:
    app, client = concurrent_app, concurrent_client
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Some text")
    configure(app, max_concurrent_asks=1)
    spy = Paused()
    app.state.llm = LLMService(spy, AsyncMock())
    question = {"question": "Some text?"}
    async with asyncio.timeout(20):
        first = asyncio.create_task(client.post(f"{path}/{route}", json=question))
        await spy.started.wait()
        busy = await client.post(f"{path}/ask", json=question)
        assert (busy.status_code, busy.headers["Retry-After"]) == (429, "2")
        assert busy.json()["error"]["code"] == "too_many_concurrent_requests"
        spy.resume.set()
        assert (await first).status_code == 200
        assert (await client.post(f"{path}/ask", json=question)).status_code == 200
    assert (await client.delete(path)).status_code == 204


async def test_background_calls_leave_room_for_users(db_settings: Settings) -> None:
    async with create_redis(db_settings) as redis:
        account = f"test-{uuid4().hex}"
        throttle = Throttle(redis, account, 100)
        # The burst is 10 calls and background work may use 5 of them.
        for _ in range(5):
            await throttle.acquire(background=True, max_wait=0)
        with pytest.raises(NoCapacityError):
            await throttle.acquire(background=True, max_wait=0)
        for _ in range(5):
            await throttle.acquire(background=False, max_wait=0)
        with pytest.raises(NoCapacityError) as error:
            await throttle.acquire(background=False, max_wait=0)
        assert 0 < error.value.retry_after <= 0.7
        # A user waits for the next free moment. Background work needs several more.
        start = monotonic()
        await throttle.acquire(background=False, max_wait=2)
        assert 0.3 < monotonic() - start < 1.5
        with pytest.raises(NoCapacityError) as error:
            await throttle.acquire(background=True, max_wait=1)
        assert error.value.retry_after > 2
        await redis.delete(f"throttle:{account}")


async def test_redis_outage_admits_users_but_not_background_work(
    db_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with create_redis(db_settings) as redis:
        monkeypatch.setattr(
            Redis, "execute_command", AsyncMock(side_effect=RedisConnectionError("offline"))
        )
        limiter, throttle = RequestLimiter(redis), Throttle(redis, "test", 100)
        for _ in range(3):
            await limiter.check(Rule("test", "x", 1))
        async with limiter.slot("test", "x", 1), limiter.slot("test", "x", 1):
            pass
        await throttle.acquire(background=False, max_wait=0)
        with pytest.raises(NoCapacityError):
            await throttle.acquire(background=True, max_wait=0)


async def test_document_quota_holds_for_concurrent_uploads(
    concurrent_app: FastAPI, concurrent_client: AsyncClient
) -> None:
    client = concurrent_client
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    configure(concurrent_app, max_documents=2)
    responses = await asyncio.gather(
        *(
            client.post(f"{path}/documents", files={"file": (f"{i}.txt", f"Text {i}".encode())})
            for i in range(6)
        )
    )
    assert sorted(response.status_code for response in responses) == [202, 202, 409, 409, 409, 409]
    refused = next(response for response in responses if response.status_code == 409)
    assert refused.json()["error"]["code"] == "quota_exceeded"
    assert refused.json()["error"]["details"] == {"resource": "documents", "limit": 2}
    documents = (await client.get(f"{path}/documents")).json()
    assert documents["total"] == 2
    # A rejected upload leaves no file behind, and deleting a document frees its place.
    prefix = path.split("/")[-1]
    stored = [
        key
        async for page in concurrent_app.state.storage.list_keys()
        for key in page
        if key.startswith(prefix)
    ]
    assert len(stored) == 2
    await client.delete(f"/documents/{documents['items'][0]['id']}")
    configure(concurrent_app, max_documents=10, max_storage_mb=1)
    large = {"file": ("large.txt", b"word " * 220_000)}
    refused = await client.post(f"{path}/documents", files=large)
    assert refused.json()["error"]["details"] == {"resource": "storage_mb", "limit": 1}
    small = await client.post(f"{path}/documents", files={"file": ("s.txt", b"small")})
    assert small.status_code == 202
    assert (await client.delete(path)).status_code == 204


async def test_large_json_body_is_rejected(client: AsyncClient) -> None:
    async def chunks() -> AsyncGenerator[bytes, None]:
        for _ in range(40):
            yield b" " * 65_536

    headers = {"Content-Type": "application/json"}
    response = await client.post("/auth/login", content=chunks(), headers=headers)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_entity_too_large"


async def test_metrics_need_a_token_and_show_stages(app: FastAPI, client: AsyncClient) -> None:
    from pydantic import SecretStr

    url = "http://test/metrics"
    assert (await client.get(url)).status_code == 404
    configure(app, metrics_token=SecretStr("scrape-me"))
    assert (await client.get(url)).status_code == 404
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Access token TTL is 15 minutes.")
    question = {"question": "What is the access token TTL?"}
    for _ in range(2):
        assert (await client.post(f"{path}/ask/stream", json=question)).status_code == 200
    response = await client.get(url, headers={"Authorization": "Bearer scrape-me"})
    assert response.status_code == 200
    text = response.text
    for line in (
        'rag_stage_duration_seconds_count{stage="embedding"}',
        'rag_stage_duration_seconds_count{stage="retrieval"}',
        'rag_stage_duration_seconds_count{stage="generation"}',
        'rag_requests_total{status="success"}',
        "rag_time_to_first_token_seconds_count",
        'provider_tokens_total{direction="input",model="fake",operation="answer"}',
        'cache_requests_total{cache="answer",result="hit"}',
        'ingestion_jobs{status="pending"} 0.0',
        'route="/workspaces/{workspace_id}/ask/stream"',
    ):
        assert line in text, line
    assert path.split("/")[-1] not in text and owner.id not in text


async def test_logs_hold_no_private_text(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines: list[str] = []

    class Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    handler = Collector()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "The vault opens with marigold.", "vault-plan.txt")
    question = {"question": "What opens the vault, periwinkle?"}
    assert (await client.post(f"{path}/ask", json=question)).status_code == 200
    chat = (await client.post(f"{path}/conversations", json={"title": "tamarind"})).json()["id"]
    url = f"/conversations/{chat}/messages"
    assert (await client.post(f"{url}/stream", json=question)).status_code == 200
    assert (await client.post(f"{path}/ask", json={"question": 5, "x": "periwinkle"})).is_error

    # Errors with private text in their messages. Tracebacks quote the source, so it is not there.
    secret, cause = question["question"], "The vault opens with " + "mari" + "gold"

    async def broken(*_: object, **__: object) -> None:
        raise ValueError(secret) from RuntimeError(cause)

    monkeypatch.setattr(app.state.llm, "generate", broken)
    assert (
        await client.post(f"{path}/ask", json={"question": "What opens it?"})
    ).status_code == 500
    monkeypatch.setattr(app.state.storage, "get", broken)
    await client.post(f"{path}/documents", files={"file": ("b.txt", b"marigold again")})

    output = "\n".join(lines)
    events = {json.loads(line)["event"] for line in lines}
    assert {"rag_pipeline_completed", "unhandled_exception", "ingestion_crashed"} <= events
    private = (
        "marigold", "periwinkle", "tamarind", "vault", PASSWORD, owner.email, owner.access,
        owner.refresh, app.state.settings.jwt_secret.get_secret_value(),
    )  # fmt: skip
    assert [word for word in private if word in output] == []
    assert "builtins.ValueError" in output and "builtins.RuntimeError" in output
