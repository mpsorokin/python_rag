"""Each delivery owns its event loop and all asynchronous resources."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from celery.signals import setup_logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import create_session_factory
from app.modules.documents.models import Document, IngestionJob
from app.modules.evaluations.runner import execute, recover_runs
from app.providers.cache.redis import RedisCache, create_redis
from app.providers.storage.s3 import S3FileStorage, create_s3_client
from app.rag.embeddings import create_embeddings
from app.rag.ingestion import IngestionService
from app.rag.jobs import LEASE, reserve_dispatches
from app.workers.broker import CLEANUP, EVALUATE, INGEST, OCR, RECOVER, create_celery, send_job
from app.workers.cleanup import cleanup

app = create_celery(get_settings())


def _configure_logging(**_: object) -> None:
    """Use the JSON format of the API. Its tracebacks leave out messages with document text."""
    configure_logging(get_settings().log_level)


setup_logging.connect(_configure_logging)


@asynccontextmanager
async def _sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # A killed container can leave a half-open TCP connection holding the job
    # row during executemany. PostgreSQL must release that lock before takeover.
    timeout = f"{int(LEASE.total_seconds() * 0.75)}s"
    engine = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"server_settings": {"transaction_timeout": timeout}},
    )
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def _ingest(job_id: UUID) -> None:
    settings = get_settings()
    async with (
        # Leave time for cancellation and resource cleanup before Celery's signal.
        asyncio.timeout(app.conf.task_soft_time_limit - 15),
        _sessions() as sessions,
        create_redis(settings) as redis,
        create_s3_client(settings) as s3,
        httpx.AsyncClient(timeout=settings.embedding_timeout_seconds) as client,
    ):
        storage = S3FileStorage(s3, settings.s3_bucket)
        embeddings = create_embeddings(settings, client, sessions)
        await IngestionService(sessions, storage, embeddings, cache=RedisCache(redis)).run(job_id)


async def _recover() -> None:
    async with _sessions() as sessions, sessions.begin() as session:
        jobs = await reserve_dispatches(session)
        formats = await session.execute(
            select(IngestionJob.id, Document.format)
            .join(Document, Document.id == IngestionJob.document_id)
            .where(IngestionJob.id.in_(jobs))
        )
        ocr = {key for key, fmt in formats if fmt.requires_ocr}
        runs = await recover_runs(session)
    for job_id in jobs:
        await send_job(app, job_id, task=OCR if job_id in ocr else INGEST)
    for run_id in runs:
        await send_job(app, run_id, task=EVALUATE)


async def _evaluate(run_id: UUID) -> None:
    async with _sessions() as sessions:
        status = await execute(sessions, run_id, get_settings(), seconds=540)
    if status == "queued":
        await send_job(app, run_id, task=EVALUATE)


def evaluate(run_id: str) -> None:
    asyncio.run(_evaluate(UUID(run_id)))


async def _cleanup() -> None:
    settings = get_settings()
    async with _sessions() as sessions, create_s3_client(settings) as s3:
        await cleanup(sessions, S3FileStorage(s3, settings.s3_bucket))


def ingest(job_id: str) -> None:
    asyncio.run(_ingest(UUID(job_id)))


def recover() -> None:
    asyncio.run(_recover())


def clean() -> None:
    asyncio.run(_cleanup())


app.task(name=INGEST)(ingest)
app.task(name=OCR)(ingest)
app.task(name=EVALUATE)(evaluate)
app.task(name=RECOVER)(recover)
app.task(name=CLEANUP)(clean)
