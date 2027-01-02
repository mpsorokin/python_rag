from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, update

from app.modules.evaluations.meter import BudgetExceededError, Meter
from app.modules.evaluations.models import EvaluationResult, EvaluationRun
from app.modules.evaluations.runner import Trial, execute, recover_runs
from app.modules.usage.models import LLMUsage
from app.modules.workspaces.models import Workspace
from tests.integration.helpers import create_workspace, invite, sign_up

pytestmark = pytest.mark.integration


async def test_evaluation_permissions_and_checkpoints(
    client: AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(client)
    viewer = await sign_up(client, "viewer@example.com")
    outsider = await sign_up(client, "outsider@example.com")
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    await invite(client, path, owner, viewer, "viewer")
    dispatch = AsyncMock()
    app.state.dispatch_evaluation = dispatch
    body = {"suite": "smoke", "budget_usd": "1"}
    url = f"{path}/evaluations"
    assert (await client.post(url, headers=viewer.headers, json=body)).status_code == 403
    assert (await client.post(url, headers=outsider.headers, json=body)).status_code == 404
    assert (await client.post(url, json=body | {"budget_usd": 0})).status_code == 422
    response = await client.post(url, json=body)
    assert response.status_code == 202, response.text
    run_id = UUID(response.json()["id"])
    dispatch.assert_awaited_once_with(run_id)
    get = f"/evaluations/{run_id}"
    assert (await client.get(get, headers=outsider.headers)).status_code == 404
    sessions, settings = app.state.session_factory, app.state.settings
    # Interrupt the second question. Recovery must keep the first bill and answer intact.
    original = Trial.measure
    with monkeypatch.context() as patch:
        calls = 0

        async def interrupt(self: Trial, *args: object) -> EvaluationResult:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("interrupted")
            return await original(self, *args)  # type: ignore[arg-type]

        patch.setattr(Trial, "measure", interrupt)
        assert await execute(sessions, run_id, settings) == "failed"
    first = (await client.get(get)).json()["results"]
    assert len(first) == 1
    assert await execute(sessions, run_id, settings) == "skipped"
    assert await execute(sessions, run_id, settings, resume=True) == "completed"
    assert await execute(sessions, run_id, settings) == "skipped"
    report = (await client.get(get, headers=viewer.headers)).json()
    assert report["status"] == "completed"
    assert len(report["results"]) == 5 and first[0] in report["results"]
    assert any("verdict" in r["details"] for r in report["results"])
    assert all(r["metrics"]["ttft_ms"] is not None for r in report["results"])
    async with sessions() as session:
        assert await session.get(Workspace, run_id) is None
        workspace = await session.get_one(Workspace, UUID(report["workspace_id"]))
        assert workspace.index_version == 0
        assert await session.scalar(
            select(LLMUsage.id).where(LLMUsage.workspace_id == workspace.id)
        )


async def test_lease_and_prepaid_limit(client: AsyncClient, app: FastAPI) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    app.state.dispatch_evaluation = AsyncMock()
    response = await client.post(
        f"{path}/evaluations", json={"suite": "smoke", "budget_usd": "0.01"}
    )
    run_id = UUID(response.json()["id"])
    sessions = app.state.session_factory
    async with sessions.begin() as session:
        assert await recover_runs(session) == []
        await session.execute(
            update(EvaluationRun)
            .where(EvaluationRun.id == run_id)
            .values(status="running", dispatch_after=datetime.now(UTC) - timedelta(seconds=10))
        )
        assert await recover_runs(session) == [run_id]
        assert await recover_runs(session) == []
        run = await session.get_one(EvaluationRun, run_id)
        run.status = "running"
    meter = Meter(sessions, run, AsyncMock(), Decimal("0.01"))
    await meter.reserve(Decimal("0.008"))
    await meter.record(
        LLMUsage(
            operation="judge",
            model="test",
            input_tokens=5,
            output_tokens=10,
            cost_usd=Decimal("0.003"),
            latency_ms=10,
        )
    )
    with pytest.raises(BudgetExceededError):
        await meter.reserve(Decimal("0.008"))
    async with sessions() as session:
        saved = await session.get_one(EvaluationRun, run_id)
        assert saved.spent_usd == Decimal("0.003")
        assert saved.reserved_usd == 0
