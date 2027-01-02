import asyncio
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select

from app.modules.usage.budget import Budget, BudgetExceededError
from app.modules.usage.models import BudgetReservation, LLMUsage, WorkspaceSpend
from app.modules.usage.service import usage_recorder
from app.rag.generation import LLMService
from tests.integration.helpers import SpyLLM, create_workspace, invite, sign_up, upload

pytestmark = pytest.mark.integration


def install(app: FastAPI, spy: SpyLLM, economy: SpyLLM | None = None, **limits: str) -> None:
    """Meter only the answers. Budgets read the settings when a call starts."""
    values = {name: Decimal(value) for name, value in limits.items()}
    settings = app.state.settings = app.state.settings.model_copy(update=values)
    sessions = app.state.session_factory
    record = usage_recorder(sessions, settings)
    app.state.llm = LLMService(spy, record, Budget(sessions, settings), economy)


async def prepare(client: AsyncClient) -> str:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await upload(client, path, "Some text about limits")
    return path


async def ask(client: AsyncClient, path: str, question: str | None = None) -> Any:
    # Every question is new, because cached answers cost nothing.
    body = {"question": question or f"What about limits {uuid4().hex}?"}
    return await client.post(f"{path}/ask", json=body)


async def test_parallel_questions_cannot_exceed_the_limit(
    concurrent_app: FastAPI, concurrent_client: AsyncClient
) -> None:
    app, client = concurrent_app, concurrent_client
    path = await prepare(client)

    class Slow(SpyLLM):
        async def generate(self, *args: Any) -> Any:
            await asyncio.sleep(0.3)
            return await super().generate(*args)

    spy = Slow(price="0.3", bound="0.3")
    install(app, spy, daily_budget_usd="1")
    responses = await asyncio.gather(*(ask(client, path) for _ in range(12)))
    assert sorted(response.status_code for response in responses) == [200] * 3 + [402] * 9
    assert len(spy.sent) == 3
    refused = next(response for response in responses if response.status_code == 402)
    error = refused.json()["error"]
    assert (error["code"], error["details"]["period"]) == ("budget_exceeded", "day")
    async with app.state.session_factory() as session:
        assert await session.scalar(select(func.sum(LLMUsage.cost_usd))) == Decimal("0.9")
        assert await session.scalar(select(WorkspaceSpend.cost_usd)) == Decimal("0.9")
        assert await session.scalar(select(func.count(BudgetReservation.id))) == 0
    assert (await client.delete(path)).status_code == 204


async def test_reservation_shrinks_to_the_real_cost(app: FastAPI, client: AsyncClient) -> None:
    path = await prepare(client)
    spy = SpyLLM(price="0.1", bound="0.5")
    install(app, spy, daily_budget_usd="1")
    # Six calls for 0.1 fit. The seventh could cost 0.5 in the worst case.
    statuses = [(await ask(client, path)).status_code for _ in range(7)]
    assert statuses == [200] * 6 + [402]


async def test_owner_limit_allows_a_cheaper_model_until_the_platform_limit(
    app: FastAPI, client: AsyncClient
) -> None:
    path = await prepare(client)
    spy = SpyLLM(price="0.4")
    cheap = SpyLLM(name="cheap", price="0.1")
    install(app, spy, cheap, daily_budget_usd="1")
    budget = {"daily_budget_usd": 0.5}
    assert (await client.patch(path, json={"settings": budget})).status_code == 200
    assert [(await ask(client, path)).status_code for _ in range(2)] == [200, 402]
    action = {"settings": {"budget_action": "cheaper_model"}}
    assert (await client.patch(path, json=action)).status_code == 200
    statuses = [(await ask(client, path)).status_code for _ in range(7)]
    assert statuses == [200] * 6 + [402]
    assert (len(spy.sent), len(cheap.sent)) == (1, 6)
    for invalid in ({"daily_budget_usd": -1}, {"budget_action": "ignore"}):
        assert (await client.patch(path, json={"settings": invalid})).status_code == 422


async def test_month_limit_and_expired_reservations(app: FastAPI, client: AsyncClient) -> None:
    path = await prepare(client)
    workspace = UUID(path.split("/")[-1])
    now = datetime.now(UTC)
    spy = SpyLLM(price="1")
    install(app, spy, monthly_budget_usd="10", daily_budget_usd="5")
    sessions = app.state.session_factory
    async with sessions.begin() as session:
        for days, cost in ((40, 100), (now.day, 50)):
            # Both belong to earlier months.
            day = (now - timedelta(days=days)).date()
            session.add(WorkspaceSpend(workspace_id=workspace, day=day, cost_usd=cost))
        crashed = now - timedelta(seconds=1)
        session.add(BudgetReservation(workspace_id=workspace, amount_usd=5, expires_at=crashed))
    assert (await ask(client, path)).status_code == 200
    async with sessions.begin() as session:
        assert await session.scalar(select(func.count(BudgetReservation.id))) == 0
        spend = await session.get_one(WorkspaceSpend, (workspace, now.date()))
        spend.cost_usd = Decimal("4.5")
    response = await ask(client, path)
    assert response.json()["error"]["details"]["period"] == "day"
    install(app, spy, monthly_budget_usd="5", daily_budget_usd="100")
    response = await ask(client, path)
    details = response.json()["error"]["details"]
    assert details["period"] == "month"
    assert datetime.fromisoformat(details["resets_at"]).day == 1


async def test_warning_is_logged_once(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    path = await prepare(client)
    install(app, SpyLLM(price="0.3"), daily_budget_usd="1.2")
    caplog.set_level(logging.WARNING, logger="app")
    usage = f"{path}/usage"
    seen = []
    for _ in range(4):
        assert (await ask(client, path)).status_code == 200
        warnings = [record for record in caplog.records if record.message == "budget_warning"]
        seen.append((len(warnings), (await client.get(usage)).json()["budget"]["day"]["status"]))
    assert seen == [(0, "ok"), (0, "ok"), (0, "ok"), (1, "exceeded")] or seen == [
        (0, "ok"), (0, "ok"), (1, "warning"), (1, "exceeded"),
    ]  # fmt: skip
    assert warnings[0].__dict__["period"] == "day"


async def test_interrupted_answer_is_billed(app: FastAPI, client: AsyncClient) -> None:
    path = await prepare(client)
    workspace = UUID(path.split("/")[-1])
    install(app, SpyLLM("Half of an answer", price="0.2"))

    async def leave(_: str) -> None:
        raise ConnectionAbortedError

    from app.providers.llm.base import GenerationOptions, Message

    with pytest.raises(ConnectionAbortedError):
        await app.state.llm.generate(
            workspace,
            "answer",
            [Message("user", "A question")],
            GenerationOptions("low", 100),
            prompt_version="test",
            on_text=leave,
        )
    async with app.state.session_factory() as session:
        row = await session.scalar(select(LLMUsage))
        assert row is not None and row.estimated
        assert row.cost_usd == Decimal("0.2") and row.input_tokens > 0 and row.output_tokens > 0
        assert await session.scalar(select(func.count(BudgetReservation.id))) == 0


async def test_evaluation_budget_counts_as_reserved(app: FastAPI, client: AsyncClient) -> None:
    path = await prepare(client)
    install(app, SpyLLM(price="0.3"), daily_budget_usd="1")

    async def dispatch(_: UUID) -> None: ...

    app.state.dispatch_evaluation = dispatch
    run = {"suite": "keyword", "budget_usd": "0.8"}
    assert (await client.post(f"{path}/evaluations", json=run)).status_code == 202
    assert (await client.post(f"{path}/evaluations", json=run)).status_code == 402
    assert (await ask(client, path)).status_code == 402
    budget = (await client.get(f"{path}/usage")).json()["budget"]
    assert Decimal(budget["reserved_usd"]) == Decimal("0.8")


async def test_embedding_calls_respect_the_limit(app: FastAPI, client: AsyncClient) -> None:
    path = await prepare(client)
    workspace = UUID(path.split("/")[-1])
    settings = app.state.settings.model_copy(update={"daily_budget_usd": Decimal(0)})
    budget = Budget(app.state.session_factory, settings)
    with pytest.raises(BudgetExceededError):
        async with budget.hold(workspace, Decimal("0.0001")):
            raise AssertionError
    # Free calls of the test provider need no reservation.
    async with budget.hold(workspace, Decimal(0)):
        pass


async def test_usage_and_analytics(app: FastAPI, client: AsyncClient) -> None:
    path = await prepare(client)
    owner_headers = dict(client.headers)
    install(app, SpyLLM(price="0.25"), daily_budget_usd="5")
    chat = (await client.post(f"{path}/conversations")).json()["id"]
    reply = await client.post(
        f"/conversations/{chat}/messages", json={"question": "What about limits?"}
    )
    assert reply.status_code == 200, reply.text
    vote = {"rating": 1}
    await client.post(f"/messages/{reply.json()['message_id']}/feedback", json=vote)
    assert (await ask(client, path)).status_code == 200

    usage = (await client.get(f"{path}/usage")).json()
    (item,) = [item for item in usage["items"] if item["operation"] == "answer"]
    assert (item["model"], item["calls"], item["input_tokens"]) == ("spy", 2, 200)
    assert Decimal(item["cost_usd"]) == Decimal(usage["total"]["cost_usd"]) == Decimal("0.5")
    assert item["day"] == datetime.now(UTC).date().isoformat()
    day = usage["budget"]["day"]
    assert (Decimal(day["limit_usd"]), Decimal(day["spent_usd"])) == (Decimal(5), Decimal("0.5"))
    assert usage["budget"]["action"] == "reject"

    analytics = (await client.get(f"{path}/analytics")).json()
    (stats,) = [item for item in analytics["operations"] if item["operation"] == "answer"]
    assert stats["calls"] == 2 and stats["latency_p95_ms"] >= stats["latency_p50_ms"] >= 0
    assert analytics["chats"][0]["replies"] == {"answered": 1}
    assert analytics["feedback"] == {"positive": 1, "negative": 0}
    assert analytics["storage"]["documents"] == 1
    past = {"from": "2020-01-01", "to": "2020-01-31"}
    assert (await client.get(f"{path}/usage", params=past)).json()["items"] == []
    for invalid in ({"from": "2020-02-01", "to": "2020-01-01"}, {"from": "2020-01-01"}):
        assert (await client.get(f"{path}/usage", params=invalid)).status_code == 422

    member = await sign_up(client, "member@example.com")
    outsider = await sign_up(client, "outsider@example.com")
    client.headers.update(owner_headers)
    owner = await sign_up(client, "unused@example.com")
    await invite(client, path, type(owner)("", "", client.headers["Authorization"][7:], ""),
                 member, "member")  # fmt: skip
    for route in ("usage", "analytics"):
        for account, status in ((member, 403), (outsider, 404)):
            denied = await client.get(f"{path}/{route}", headers=account.headers)
            assert denied.status_code == status
