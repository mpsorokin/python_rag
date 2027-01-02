import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import ApiSettings
from app.main import create_app, lifespan

pytestmark = pytest.mark.integration


async def _get_ready(settings: ApiSettings) -> tuple[int, dict[str, str]]:
    app = create_app(settings)
    async with (
        lifespan(app),
        AsyncClient(transport=ASGITransport(app), base_url="http://test") as client,
    ):
        response = await client.get("/health/ready")
        return response.status_code, response.json()["checks"]


async def test_ready_with_real_services() -> None:
    assert await _get_ready(ApiSettings()) == (200, {"postgres": "ok", "redis": "ok", "s3": "ok"})


async def test_wrong_password_is_not_ready() -> None:
    settings = ApiSettings(redis_password="wrong")
    assert await _get_ready(settings) == (
        503,
        {"postgres": "ok", "redis": "error", "s3": "ok"},
    )
