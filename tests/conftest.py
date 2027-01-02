import logging
from collections.abc import Iterator

import httpx
import httpx2
import pytest

from app.core.config import ApiSettings


@pytest.fixture(autouse=True, scope="session")
def offline_providers() -> Iterator[None]:
    # Windows Proactor can bypass socket.connect. Block both SDK transports before DNS,
    # even with a local proxy configured. MockTransport and ASGITransport still work.
    async def local_only(transport: object, request: httpx.Request | httpx2.Request) -> object:
        if request.url.host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError("External HTTP disabled in tests")
        if isinstance(transport, httpx.AsyncHTTPTransport) and isinstance(request, httpx.Request):
            return await send(transport, request)
        if isinstance(transport, httpx2.AsyncHTTPTransport) and isinstance(request, httpx2.Request):
            return await send2(transport, request)
        raise TypeError("Unsupported transport")

    send = httpx.AsyncHTTPTransport.handle_async_request
    send2 = httpx2.AsyncHTTPTransport.handle_async_request
    with pytest.MonkeyPatch.context() as patch:
        for cls in (httpx.AsyncHTTPTransport, httpx2.AsyncHTTPTransport):
            patch.setattr(cls, "handle_async_request", local_only)
        yield


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """Restore the root logger after create_app() reconfigures it."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers, root.level = handlers, level


@pytest.fixture
def fake_settings() -> ApiSettings:
    """Use unreachable hosts and ignore .env."""
    return ApiSettings(
        _env_file=None,
        environment="test",
        jwt_secret="test-only-secret-for-signing-access-tokens",
        postgres_host="postgres.invalid",
        postgres_user="user",
        postgres_password="pg-secret-value",
        postgres_db="db",
        redis_host="redis.invalid",
        redis_password="redis-secret-value",
        s3_endpoint_url="http://s3.invalid",
        s3_access_key="s3-access-value",
        s3_secret_key="s3-secret-value",
        s3_bucket="bucket",
    )
