"""Disposable PostgreSQL databases for integration tests and migration checks."""

import asyncio
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import ApiSettings, RateLimits

# All tests share one address and one Redis, so the defaults would make them fail at random.
UNLIMITED = RateLimits(**dict.fromkeys(RateLimits.model_fields, 1_000_000))


async def _execute_ddl(settings: ApiSettings, statement: str) -> None:
    engine = create_async_engine(
        settings.database_url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql(statement)
    finally:
        await engine.dispose()


@contextmanager
def temporary_database(*, template: str | None = None) -> Iterator[ApiSettings]:
    # Only the locally generated identifier can reach DROP DATABASE.
    name = f"knowledgehub_test_{uuid4().hex}"
    settings = ApiSettings(
        environment="test",
        postgres_db=name,
        jwt_secret=secrets.token_urlsafe(48),
        embedding_provider="fake",
        # Never spend money on tests, even if .env holds a real key.
        llm_answer_model="fake",
        llm_fallback_models="",
        llm_utility_model="fake",
        llm_budget_model="",
        rate_limit=UNLIMITED,
    )
    create = f"CREATE DATABASE {name}"
    if template:
        if not re.fullmatch(r"knowledgehub_test_[a-f0-9]{32}", template):
            raise ValueError("Expected a disposable test database")
        create += f" TEMPLATE {template}"
    asyncio.run(_execute_ddl(settings, create))
    try:
        yield settings
    finally:
        asyncio.run(_execute_ddl(settings, f"DROP DATABASE {name}"))
