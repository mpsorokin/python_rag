from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection, async_sessionmaker

from app.core.config import Settings
from app.db.session import create_engine
from app.main import create_app, lifespan
from tests.database import temporary_database


@pytest.fixture(scope="session")
def db_settings() -> Iterator[Settings]:
    with temporary_database() as settings:
        config = Config("alembic.ini")
        config.attributes["database_url"] = settings.database_url
        command.upgrade(config, "head")
        yield settings


@pytest.fixture
async def connection(db_settings: Settings) -> AsyncIterator[AsyncConnection]:
    engine = create_engine(db_settings)
    try:
        async with engine.connect() as conn:
            transaction = await conn.begin()
            try:
                yield conn
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest.fixture
async def client(db_settings: Settings, connection: AsyncConnection) -> AsyncIterator[AsyncClient]:
    app = create_app(db_settings)
    async with lifespan(app):
        # A service commit only releases a savepoint inside the test transaction.
        app.state.session_factory = async_sessionmaker(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        async with AsyncClient(transport=ASGITransport(app), base_url="http://test/api/v1") as api:
            yield api
