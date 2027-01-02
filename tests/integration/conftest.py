from collections.abc import AsyncIterator, Awaitable, Iterator
from typing import TYPE_CHECKING, Any, BinaryIO
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection, async_sessionmaker

from app.core.config import ApiSettings
from app.db.session import create_engine
from app.main import create_app, lifespan
from app.modules.usage.service import usage_recorder
from app.providers.llm.factory import create_llm, create_utility_llm
from app.providers.storage.s3 import S3FileStorage, create_s3_client
from app.rag.generation import LLMService
from app.rag.ingestion import IngestionService
from app.rag.reranking import LLMReranker
from app.rag.rewriting import LLMQueryRewriter
from tests.database import temporary_database
from tests.integration.helpers import OUTBOX

if TYPE_CHECKING:
    from types_aiobotocore_s3 import S3Client


@pytest.fixture(scope="session")
def db_settings() -> Iterator[ApiSettings]:
    with temporary_database() as settings:
        config = Config("alembic.ini")
        config.attributes["database_url"] = settings.database_url
        command.upgrade(config, "head")
        yield settings


@pytest.fixture
async def connection(db_settings: ApiSettings) -> AsyncIterator[AsyncConnection]:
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


class TrackingStorage(S3FileStorage):
    """Remember uploaded files, because rolling back the database does not remove them."""

    def __init__(self, client: "S3Client", bucket: str) -> None:
        super().__init__(client, bucket)
        self.keys: list[str] = []

    async def put(self, key: str, file: BinaryIO) -> None:
        self.keys.append(key)
        await super().put(key, file)


def use_inline_worker(app: FastAPI) -> None:
    """Keep the test transaction visible to ingestion without publishing to the real queue."""
    app.state.ingestion = IngestionService(
        app.state.session_factory, app.state.storage, app.state.embeddings, cache=app.state.cache
    )

    async def dispatch(job_id: UUID) -> None:
        await app.state.ingestion.run(job_id)

    app.state.dispatch = dispatch


async def one_by_one(*calls: Awaitable[Any], return_exceptions: bool) -> list[Any]:
    return [await call for call in calls]


@pytest.fixture
def sequential_searches() -> Iterator[None]:
    """Sessions of one test share a connection. Tests of concurrency run both searches at once."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("app.rag.retrieval.hybrid.gather", one_by_one)
        yield


@pytest.fixture
async def app(
    db_settings: ApiSettings, connection: AsyncConnection, sequential_searches: None
) -> AsyncIterator[FastAPI]:
    app = create_app(db_settings)
    async with lifespan(app), create_s3_client(db_settings) as s3:
        # A service commit only releases a savepoint inside the test transaction.
        app.state.session_factory = async_sessionmaker(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        storage = TrackingStorage(s3, db_settings.s3_bucket)
        app.state.storage = storage
        use_inline_worker(app)
        app.state.mailer = OUTBOX
        record = usage_recorder(app.state.session_factory)
        utility = LLMService(create_utility_llm(db_settings, 5), record)
        app.state.llm = LLMService(create_llm(db_settings), record)
        app.state.summarizer = utility
        app.state.rewriter = LLMQueryRewriter(utility, db_settings.llm_utility_effort)
        app.state.reranker = LLMReranker(utility, db_settings.llm_utility_effort)
        yield app
        for key in storage.keys:
            await S3FileStorage.delete_prefix(storage, key)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test/api/v1") as api:
        yield api


@pytest.fixture
def isolated_db(db_settings: ApiSettings) -> Iterator[ApiSettings]:
    # Concurrent requests need independent commits. Clone the migrated database per test.
    with temporary_database(template=db_settings.postgres_db) as settings:
        yield settings


@pytest.fixture
async def concurrent_app(isolated_db: ApiSettings) -> AsyncIterator[FastAPI]:
    app = create_app(isolated_db)
    async with lifespan(app):
        use_inline_worker(app)
        app.state.mailer = OUTBOX
        yield app


@pytest.fixture
async def concurrent_client(concurrent_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(concurrent_app), base_url="http://test/api/v1"
    ) as client:
        yield client
