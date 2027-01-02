import asyncio
import json
import logging
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from app.api.health import ReadinessProbe, get_readiness_probe
from app.core.config import ApiSettings
from app.core.exceptions import AppError
from app.core.logging import JsonFormatter
from app.main import create_app


class DocumentNotFoundError(AppError):
    status_code = 404
    code = "document_not_found"


class Credentials(BaseModel):
    email: str
    password: int


async def _ok() -> None:
    return None


async def _fail() -> None:
    raise ConnectionError("password=very-secret")


async def _hang() -> None:
    await asyncio.sleep(60)


@pytest.fixture
def app(fake_settings: ApiSettings) -> FastAPI:
    app = create_app(fake_settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("internal detail")

    @app.get("/missing")
    async def missing() -> None:
        raise DocumentNotFoundError("Document not found", details={"id": "doc_1"})

    @app.post("/login")
    async def login(body: Credentials) -> None: ...

    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        yield client


async def test_live_does_not_touch_dependencies(client: AsyncClient) -> None:
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_reports_each_dependency(app: FastAPI, client: AsyncClient) -> None:
    probe = ReadinessProbe({"postgres": _ok, "redis": _fail, "s3": _hang}, timeout_seconds=0.05)
    app.dependency_overrides[get_readiness_probe] = lambda: probe
    response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "error",
        "checks": {"postgres": "ok", "redis": "error", "s3": "error"},
    }


async def test_app_error_format(client: AsyncClient) -> None:
    response = await client.get("/missing")
    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "document_not_found",
            "message": "Document not found",
            "details": {"id": "doc_1"},
            "request_id": response.headers["X-Request-ID"],
        }
    }


async def test_unknown_route_uses_error_format(client: AsyncClient) -> None:
    response = await client.get("/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_validation_error_does_not_echo_input(client: AsyncClient) -> None:
    response = await client.post("/login", json={"email": "a@b.c", "password": "hunter2"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert response.json()["error"]["details"][0]["loc"] == ["body", "password"]
    assert "hunter2" not in response.text


async def test_unhandled_error_keeps_request_id_and_hides_details(
    client: AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    response = await client.get("/boom", headers={"X-Request-ID": "my-id-1"})
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "my-id-1"
    assert response.json()["error"]["request_id"] == "my-id-1"
    assert "internal detail" not in response.text


async def test_logs_carry_request_id(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    lines: list[str] = []

    class Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    handler = Collector()
    handler.setFormatter(JsonFormatter())
    logging.getLogger().addHandler(handler)
    await client.get("/boom", headers={"X-Request-ID": "r1", "X-Correlation-ID": "c1"})

    events = {entry["event"]: entry for entry in map(json.loads, lines)}
    assert {"unhandled_exception", "http_request"} <= events.keys()
    for name in ("unhandled_exception", "http_request"):
        assert events[name]["request_id"] == "r1"
        assert events[name]["correlation_id"] == "c1"
    assert events["http_request"]["status_code"] == 500
    assert "RuntimeError" in events["unhandled_exception"]["exception"]


@pytest.mark.parametrize("bad_id", ["a b", "x" * 65, 'a"}{'])
async def test_unsafe_request_id_is_replaced(client: AsyncClient, bad_id: str) -> None:
    response = await client.get("/health/live", headers={"X-Request-ID": bad_id})
    assert response.headers["X-Request-ID"].startswith("req_")
