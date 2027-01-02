"""Run the application with the rights of its own database roles, not as the owner."""

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import event, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import main
from app.core.config import ApiSettings, StoreSettings
from app.db import rls
from app.db.session import create_engine, create_session_factory
from app.modules.audit.models import AuditEvent
from app.modules.conversations.models import ChatMessage
from app.modules.documents.models import DocumentChunk, IngestionJob
from app.modules.evaluations.models import EvaluationRun
from app.modules.evaluations.runner import execute, recover_runs
from app.modules.workspaces.models import Workspace
from app.providers.storage.s3 import S3FileStorage
from app.rag import jobs
from app.rag.embeddings import create_embeddings
from app.rag.ingestion import IngestionService
from app.workers.cleanup import cleanup
from scripts.init_roles import API, REQUEST, WORKER, grant_roles
from tests.integration.helpers import OUTBOX, create_workspace, invite, sign_up

pytestmark = pytest.mark.integration

type Sessions = async_sessionmaker[AsyncSession]


def log_in_as(role: str) -> Callable[[StoreSettings], AsyncEngine]:
    """The session user decides about SET ROLE, as after a real login. Keeps the passwords."""

    def connect(settings: StoreSettings) -> AsyncEngine:
        engine = create_engine(settings)

        def authorize(connection: Any, _: object) -> None:
            cursor = connection.cursor()
            cursor.execute(f"SET SESSION AUTHORIZATION {role}")
            cursor.close()
            connection.commit()

        event.listen(engine.sync_engine, "connect", authorize)
        return engine

    return connect


@asynccontextmanager
async def sessions_of(settings: ApiSettings, role: str) -> AsyncIterator[Sessions]:
    engine = log_in_as(role)(settings)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture
async def owner_sessions(isolated_db: ApiSettings) -> AsyncIterator[Sessions]:
    engine = create_engine(isolated_db)
    try:
        async with engine.begin() as connection:
            await grant_roles(connection)
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture
async def worker(isolated_db: ApiSettings, owner_sessions: Sessions) -> AsyncIterator[Sessions]:
    async with sessions_of(isolated_db, WORKER) as sessions:
        yield sessions


@pytest.fixture
async def app(
    isolated_db: ApiSettings, worker: Sessions, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FastAPI]:
    monkeypatch.setattr(main, "create_engine", log_in_as(API))
    settings = isolated_db.model_copy(
        update={"request_rls": True, "metrics_token": SecretStr("metrics")}
    )
    app = main.create_app(settings)
    async with main.lifespan(app), AsyncClient() as http:
        app.state.mailer = OUTBOX
        # Ingestion runs in another process, with another role and without a user.
        embeddings = create_embeddings(settings, http, worker)
        ingestion = IngestionService(worker, app.state.storage, embeddings)

        async def dispatch(job_id: UUID) -> None:
            with anonymous():
                await ingestion.run(job_id)

        app.state.dispatch = dispatch
        yield app


@contextmanager
def anonymous() -> Iterator[None]:
    token = rls.identity.set(None)
    try:
        yield
    finally:
        rls.identity.reset(token)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test/api/v1") as api:
        yield api


async def denied(sessions: Sessions, statement: str) -> None:
    async with sessions() as session:
        with pytest.raises(DBAPIError, match=r"permission denied|must be owner"):
            await session.execute(text(statement))


async def test_processes_cannot_exceed_their_rights(
    isolated_db: ApiSettings, owner_sessions: Sessions, worker: Sessions
) -> None:
    async with owner_sessions() as session:
        owned = await session.scalar(
            text("SELECT count(*) FROM pg_tables WHERE tableowner LIKE 'knowledgehub\\_%'")
        )
        assert owned == 0
    async with sessions_of(isolated_db, API) as api:
        for role in (None, REQUEST):

            async def refuse(statement: str, role: str | None = role) -> None:
                switch = f"SET LOCAL ROLE {role}; " if role else ""
                async with api() as session:
                    if switch:
                        await session.execute(text(switch))
                    with pytest.raises(DBAPIError, match=r"permission denied|must be owner"):
                        await session.execute(text(statement))

            for statement in (
                "CREATE TABLE extra (id int)",
                "ALTER TABLE users ADD COLUMN extra int",
                "DROP POLICY tenant ON documents",
                "DELETE FROM users",
                "UPDATE users SET blocked_at = NULL",
                "UPDATE audit_events SET result = 'denied'",
                "DELETE FROM audit_events",
                "TRUNCATE audit_events",
                "SET ROLE knowledgehub_worker",
            ):
                await refuse(statement)
        # Before SET ROLE there is no workspace data, afterwards no credentials.
        for table in ("documents", "messages", "ingestion_jobs", "audit_events"):
            await denied(api, f"SELECT * FROM {table}")  # noqa: S608
        for column in ("password_hash FROM users", "token_hash FROM refresh_tokens"):
            await refuse(f"SELECT {column}")
    for table in (
        "users",
        "refresh_tokens",
        "invitations",
        "conversations",
        "messages",
        "feedback",
        "message_sources",
        "audit_events",
    ):
        await denied(worker, f"SELECT * FROM {table}")  # noqa: S608
    await denied(worker, "CREATE TABLE extra (id int)")


async def test_application_works_with_restricted_roles(
    app: FastAPI, client: AsyncClient, owner_sessions: Sessions, worker: Sessions
) -> None:
    owner = await sign_up(client)
    path = await create_workspace(client, owner)
    member = await sign_up(client, "member@example.com")
    await invite(client, path, owner, member, "member")
    guest = {"email": "guest@example.com", "role": "viewer"}
    sent = await client.post(f"{path}/invitations", headers=owner.headers, json=guest)
    assert sent.status_code == 201, sent.text
    token = OUTBOX.tokens[guest["email"]]
    body = {"email": guest["email"], "password": "example-password", "invitation": token}
    joined = await client.post("/auth/register", json=body)
    assert joined.status_code == 201, joined.text
    members = await client.get(f"{path}/members", headers=owner.headers)
    assert [item["role"] for item in members.json()["items"]] == ["owner", "member", "viewer"]
    pair = await client.post("/auth/refresh", json={"refresh_token": member.refresh})
    assert pair.status_code == 200

    file = {"file": ("guide.txt", b"Access tokens expire after 15 minutes.")}
    document = await client.post(f"{path}/documents", headers=owner.headers, files=file)
    url = f"/documents/{document.json()['id']}"
    assert (await client.get(f"{url}/status", headers=owner.headers)).json()["status"] == "ready"
    chat = await client.post(f"{path}/conversations", headers=member.headers)
    messages = f"/conversations/{chat.json()['id']}/messages"
    question = {"question": "When do access tokens expire?"}
    reply = await client.post(messages, headers=member.headers, json=question)
    assert reply.status_code == 200 and reply.json()["sources"], reply.text
    vote = f"/messages/{reply.json()['message_id']}/feedback"
    assert (await client.post(vote, headers=member.headers, json={"rating": 1})).status_code == 200

    # The owner sees counts of a private chat, but not the chat.
    assert (await client.get(messages, headers=owner.headers)).status_code == 404
    analytics = (await client.get(f"{path}/analytics", headers=owner.headers)).json()
    assert analytics["chats"][0]["replies"] == {"answered": 1}
    assert analytics["feedback"] == {"positive": 1, "negative": 0}
    assert (await client.get(f"{path}/usage", headers=owner.headers)).status_code == 200

    # Queue metrics have no user. Recovery and cleanup have none either.
    async with owner_sessions.begin() as session:
        await session.execute(
            update(IngestionJob).values(status="pending", dispatch_after=func.now())
        )
    monitor = {"Authorization": "Bearer metrics"}
    scrape = await client.get("http://test/metrics", headers=monitor)
    assert 'ingestion_jobs{status="pending"} 1.0' in scrape.text
    async with worker.begin() as session:
        assert len(await jobs.reserve_dispatches(session)) == 1
    async with owner_sessions.begin() as session:
        await session.execute(update(IngestionJob).values(status="ready"))

    assert (await client.delete(url, headers=owner.headers)).status_code == 204
    assert (await client.delete(path, headers=owner.headers)).status_code == 204
    async with owner_sessions() as session:
        space = UUID(path.split("/")[-1])
        actions = await session.scalars(
            select(AuditEvent.action).where(AuditEvent.workspace_id == space)
        )
        assert {"member.join", "document.delete", "workspace.delete"} <= set(actions)


async def test_private_chats_in_unfiltered_sql(
    app: FastAPI, client: AsyncClient, isolated_db: ApiSettings
) -> None:
    owner = await sign_up(client)
    member = await sign_up(client, "member@example.com")
    path = await create_workspace(client, owner)
    await invite(client, path, owner, member, "member")
    file = {"file": ("guide.txt", b"Access tokens expire after 15 minutes.")}
    await client.post(f"{path}/documents", headers=owner.headers, files=file)
    texts = {}
    for account in (owner, member):
        chat = await client.post(f"{path}/conversations", headers=account.headers)
        question = {"question": f"When do access tokens expire, asks {account.email}?"}
        reply = await client.post(
            f"/conversations/{chat.json()['id']}/messages", headers=account.headers, json=question
        )
        message = reply.json()["message_id"]
        vote = await client.post(
            f"/messages/{message}/feedback", headers=account.headers, json={"rating": 1}
        )
        assert vote.status_code == 200
        texts[account.id] = (chat.json()["id"], message, question["question"])

    space = path.split("/")[-1]
    async with sessions_of(isolated_db, API) as sessions, sessions() as session:
        backends = set()
        # One pooled connection serves both users in turn.
        for account in (owner, member, owner):
            chat_id, message_id, question_text = texts[account.id]
            with anonymous():
                await rls.authenticate(session, UUID(account.id), space)
                backends.add(await session.scalar(text("SELECT pg_backend_pid()")))

                async def column(query: str) -> set[str]:
                    return {str(value) for value in await session.scalars(text(query))}

                assert await column("SELECT id FROM conversations") == {chat_id}
                assert await column("SELECT content FROM messages WHERE role = 'user'") == {
                    question_text
                }
                # These tables only know the message, not the workspace or the author.
                for table in ("message_sources", "feedback"):
                    query = f"SELECT message_id FROM {table}"  # noqa: S608
                    assert await column(query) == {message_id}
                changed = await session.execute(text("UPDATE feedback SET rating = -1"))
                assert changed.rowcount == 1  # type: ignore[attr-defined]
                foreign = next(item for key, item in texts.items() if key != account.id)
                with pytest.raises(DBAPIError, match="row-level security"):
                    await session.execute(
                        text(
                            "INSERT INTO conversations (id, workspace_id, user_id, title) "
                            "VALUES (:id, :space, :user, 'forged')"
                        ),
                        {
                            "id": uuid4(),
                            "space": UUID(space),
                            "user": UUID(next(key for key in texts if key != account.id)),
                        },
                    )
                await session.rollback()
                # Functions of the analytics page count both chats for administrators only.
                await rls.authenticate(session, UUID(account.id), space)
                now = datetime.now(UTC)
                replies = await session.scalar(
                    text("SELECT sum(replies) FROM chat_replies(:space, :since, :until)"),
                    {
                        "space": UUID(space),
                        "since": now - timedelta(days=1),
                        "until": now + timedelta(days=1),
                    },
                )
                assert replies == (2 if account is owner else None)
                assert foreign[0] != chat_id
            await session.rollback()
        # Without a user nothing is visible.
        await session.execute(text(f"SET LOCAL ROLE {REQUEST}"))
        assert await session.scalar(select(func.count()).select_from(ChatMessage)) == 0
        assert len(backends) == 1


async def test_audit_log_is_append_only_and_personal(
    app: FastAPI, client: AsyncClient, isolated_db: ApiSettings
) -> None:
    owner = await sign_up(client)
    admin = await sign_up(client, "admin@example.com")
    path = await create_workspace(client, owner)
    await invite(client, path, owner, admin, "admin")
    space = path.split("/")[-1]
    async with sessions_of(isolated_db, API) as sessions, sessions() as session:
        for account, visible in ((owner, 2), (admin, 0)):
            with anonymous():
                await rls.authenticate(session, UUID(account.id), space)
                count = select(func.count()).select_from(AuditEvent)
                assert await session.scalar(count) == visible
                # Nobody can write in the name of another user.
                with pytest.raises(DBAPIError, match="row-level security"):
                    await session.execute(
                        text(
                            "INSERT INTO audit_events "
                            "(id, actor_id, workspace_id, action, result, details) "
                            "VALUES (:id, :id, :space, 'member.role', 'success', '{}')"
                        ),
                        {"id": uuid4(), "space": UUID(space)},
                    )
            await session.rollback()


async def test_background_work_with_the_worker_role(
    app: FastAPI, client: AsyncClient, isolated_db: ApiSettings, worker: Sessions
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    file = {"file": ("guide.txt", b"Access tokens expire after 15 minutes.")}
    document = (await client.post(f"{path}/documents", files=file)).json()["id"]
    await client.post(f"/documents/{document}/reindex")
    storage = app.state.storage
    assert isinstance(storage, S3FileStorage)
    with pytest.MonkeyPatch.context() as patch:

        async def nothing(*, before: datetime) -> AsyncIterator[list[str]]:
            yield [f"{uuid4()}/{uuid4()}/{uuid4()}"]

        patch.setattr(storage, "list_keys", nothing)
        patch.setattr(storage, "delete_keys", AsyncMock())
        await cleanup(worker, storage)
    async with worker() as session:
        assert await session.scalar(select(func.count()).select_from(DocumentChunk)) == 1

    app.state.dispatch_evaluation = AsyncMock()
    body = {"suite": "keyword", "budget_usd": "0.01"}
    run = await client.post(f"{path}/evaluations", json=body)
    run_id = UUID(run.json()["id"])
    async with worker.begin() as session:
        await session.execute(update(EvaluationRun).values(dispatch_after=func.now()))
        assert await recover_runs(session) == [run_id]
    assert await execute(worker, run_id, isolated_db) in ("completed", "queued")
    async with worker() as session:
        # The index of the evaluation is a temporary workspace.
        assert await session.get(Workspace, run_id) is None
