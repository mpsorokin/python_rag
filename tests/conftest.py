import logging
from collections.abc import Iterator

import pytest

from app.core.config import Settings


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """create_app() перенастраивает корневой логгер, возвращаем его для других тестов."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers, root.level = handlers, level


@pytest.fixture
def fake_settings() -> Settings:
    """Настройки без .env и без рабочих адресов."""
    return Settings(
        _env_file=None,
        environment="test",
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
