import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import event, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.modules.documents.models import DocumentChunk, DocumentVersion, IngestionJob, JobStatus
from app.providers.cache import keys
from app.providers.cache.redis import create_redis
from app.providers.embeddings.base import TransientEmbeddingError
from app.rag import jobs
from app.rag.ingestion import fail_version
from app.workers.cleanup import cleanup
from tests.integration.helpers import create_workspace, sign_up, upload

pytestmark = pytest.mark.integration


@pytest.fixture
async def path(client: AsyncClient) -> str:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    return await create_workspace(client, owner)


async def test_resume_only_missing_embeddings(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.rag.ingestion._INSERT_BATCH", 2)
    settings = {"chunk_size": 5, "chunk_overlap": 0, "chunk_strategy": "fixed"}
    await client.patch(path, json={"settings": settings})
    sent = AsyncMock()
    monkeypatch.setattr(app.state, "dispatch", sent)
    data = b"First section is here. Second section is there. Third section contains more text."
    response = await client.post(f"{path}/documents", files={"file": ("sample.txt", data)})
    assert sent.await_args
    job_id: UUID = sent.await_args.args[0]
    url = f"/documents/{response.json()['id']}"
    service = app.state.embeddings
    embed = service.embed_documents
    calls: list[str] = []

    async def interrupted(workspace: UUID, texts: list[str]) -> Any:
        if calls:
            raise asyncio.CancelledError
        calls.extend(texts)
        return await embed(workspace, texts)

    with monkeypatch.context() as patch:
        patch.setattr(service, "embed_documents", interrupted)
        with pytest.raises(asyncio.CancelledError):
            await app.state.ingestion.run(job_id)
    status = (await client.get(f"{url}/status")).json()
    assert status["status"] == "embedding" and 40 < status["progress"] < 95
    assert not status["searchable"]
    assert (await client.post(f"{path}/search", json={"query": "First"})).json()["items"] == []
    stored = select(DocumentChunk.id, DocumentChunk.content).order_by(DocumentChunk.chunk_index)
    before = (await connection.execute(stored)).all()
    assert len(before) > 2
    assert await connection.scalar(select(func.count(DocumentChunk.embedding))) == 2

    await connection.execute(update(IngestionJob).values(locked_until=func.now()))
    async with app.state.session_factory.begin() as session:
        assert await jobs.reserve_dispatches(session) == [job_id]
        assert not await jobs.reserve_dispatches(session)
    resume = AsyncMock(wraps=embed)
    monkeypatch.setattr(service, "embed_documents", resume)
    monkeypatch.setattr(app.state.storage, "get", AsyncMock(side_effect=AssertionError))
    await app.state.ingestion.run(job_id)
    assert (await client.get(f"{url}/status")).json()["status"] == "ready"
    assert (await connection.execute(stored)).all() == before
    assert await connection.scalar(select(func.count(DocumentChunk.embedding))) == len(before)
    assert [text for call in resume.await_args_list for text in call.args[1]] == [
        row.content for row in before[2:]
    ]
    assert (await client.get(path)).json()["index_version"] == 1
    async with create_redis(app.state.settings) as redis:
        key = keys.progress(job_id, 2)
        assert await redis.get(key) == b"100"
        assert 0 < await redis.ttl(key) <= 3600


async def test_unsent_job_and_expired_owner_cannot_overwrite_successor(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state, "dispatch", AsyncMock())
    await client.post(f"{path}/documents", files={"file": ("a.txt", b"one")})
    await connection.execute(update(IngestionJob).values(dispatch_after=func.now()))
    sessions = app.state.session_factory
    async with sessions.begin() as session:
        (job_id,) = await jobs.reserve_dispatches(session)
        old = await jobs.claim(session, job_id)
        assert old and old.attempts == 1
    await connection.execute(update(IngestionJob).values(locked_until=func.now()))
    async with sessions.begin() as session:
        new = await jobs.claim(session, job_id)
        assert new and new.attempts == 2
    async with sessions.begin() as session:
        with pytest.raises(jobs.JobAbandonedError):
            await jobs.advance(session, old, progress=50)
        await fail_version(session, old, "stale", "stale")
        assert await session.scalar(select(IngestionJob.status)) == JobStatus.EXTRACTING
        assert not await jobs.reserve_dispatches(session)


async def test_long_retry_after_survives_redelivery(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = app.state.embeddings.embed_documents
    mock = AsyncMock(side_effect=TransientEmbeddingError(120))
    monkeypatch.setattr(app.state.embeddings, "embed_documents", mock)
    await client.post(f"{path}/documents", files={"file": ("a.txt", b"rate limit")})
    row = (
        await connection.execute(
            select(
                IngestionJob.id, IngestionJob.status, IngestionJob.retry_at, IngestionJob.started_at
            )
        )
    ).one()
    assert row.status == JobStatus.PENDING
    assert row.retry_at - row.started_at >= timedelta(seconds=120)
    await app.state.ingestion.run(row.id)
    mock.assert_awaited_once()
    monkeypatch.setattr(app.state.embeddings, "embed_documents", original)
    await connection.execute(
        update(IngestionJob).values(retry_at=func.now(), dispatch_after=func.now())
    )
    async with app.state.session_factory.begin() as session:
        assert await jobs.reserve_dispatches(session) == [row.id]
    await app.state.ingestion.run(row.id)
    assert await connection.scalar(select(IngestionJob.status)) == JobStatus.READY


async def test_cleanup_keeps_referenced_uploads_and_current_chunks(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = await upload(client, path, "reused file")
    old = (await connection.execute(select(DocumentVersion.__table__))).one()
    await client.post(f"/documents/{document}/reindex")
    await connection.execute(
        insert(DocumentChunk).values(
            workspace_id=old.workspace_id,
            document_id=old.document_id,
            document_version_id=old.id,
            chunk_index=1,
            content="stale",
            token_count=1,
        )
    )
    orphan = f"{uuid4()}/{uuid4()}/{uuid4()}"

    async def objects(*, before: datetime) -> AsyncIterator[list[str]]:
        assert datetime.now(UTC) - before >= timedelta(days=1)
        yield [old.storage_key, orphan, "outside.txt"]

    storage = app.state.storage
    remove = AsyncMock()
    monkeypatch.setattr(storage, "list_keys", objects)
    monkeypatch.setattr(storage, "delete_keys", remove)
    await cleanup(app.state.session_factory, storage)
    remove.assert_awaited_once_with([orphan])
    assert list(await connection.scalars(select(DocumentChunk.content))) == ["reused file"]


async def test_embedding_outage_backs_off_then_fails(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failing = AsyncMock(side_effect=TransientEmbeddingError())
    monkeypatch.setattr(app.state.embeddings, "embed_documents", failing)
    response = await client.post(f"{path}/documents", files={"file": ("d.txt", b"unavailable")})
    for attempt in range(1, jobs.MAX_ATTEMPTS):
        row = (
            await connection.execute(
                select(
                    IngestionJob.id,
                    IngestionJob.attempts,
                    IngestionJob.retry_at,
                    func.clock_timestamp().label("now"),
                )
            )
        ).one()
        assert row.attempts == attempt
        delay = 10 * 2 ** (attempt - 1)
        assert delay - 5 <= (row.retry_at - row.now).total_seconds() <= delay
        await connection.execute(update(IngestionJob).values(retry_at=func.now()))
        await app.state.ingestion.run(row.id)
    status = (await client.get(f"/documents/{response.json()['id']}/status")).json()
    assert status["status"] == "failed"
    assert status["error"]["code"] == "embedding_unavailable"
    assert failing.await_count == jobs.MAX_ATTEMPTS
    assert await connection.scalar(select(func.count()).select_from(DocumentChunk)) == 0


async def test_heartbeat_renews_a_live_lease(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state, "dispatch", AsyncMock())
    await client.post(f"{path}/documents", files={"file": ("d.txt", b"waiting")})
    job_id = await connection.scalar(select(IngestionJob.id))
    assert job_id is not None
    monkeypatch.setattr(jobs, "LEASE", timedelta(seconds=1))
    sessions = app.state.session_factory
    async with sessions.begin() as session:
        job = await jobs.claim(session, job_id)
        assert job and job.locked_until
    renewed = asyncio.Event()
    advance = jobs.advance

    async def observe(session: AsyncSession, *args: Any, **kwargs: Any) -> None:
        event.listen(session.sync_session, "after_commit", lambda _: renewed.set())
        await advance(session, *args, **kwargs)

    monkeypatch.setattr(jobs, "advance", observe)
    async with asyncio.timeout(5), jobs.renew_lease(sessions, job):
        await renewed.wait()
    expiry = await connection.scalar(select(IngestionJob.locked_until))
    assert expiry and expiry > job.locked_until
