import asyncio
from http import HTTPStatus
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.modules.documents.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
    JobStatus,
)
from app.modules.documents.uploads import MAX_FILE_BYTES
from app.providers.storage.base import StorageUnavailableError, StoredFileNotFoundError
from app.rag.jobs import MAX_ATTEMPTS
from tests.files import make_docx, make_pdf
from tests.integration.helpers import Account, create_workspace, invite, sign_up

pytestmark = pytest.mark.integration

GUIDE = "# Guide\n\n" + "\n\n".join(f"Paragraph number {n}." for n in range(60))


async def upload(
    client: AsyncClient, path: str, name: str = "guide.md", data: bytes | str = GUIDE
) -> Response:
    content = data.encode() if isinstance(data, str) else data
    return await client.post(f"{path}/documents", files={"file": (name, content)})


async def error_of(client: AsyncClient, document_id: str) -> Any:
    status = (await client.get(f"/documents/{document_id}/status")).json()
    assert status["status"] == "failed"
    return status["error"]


@pytest.fixture
async def owner(client: AsyncClient) -> Account:
    account = await sign_up(client)
    client.headers.update(account.headers)
    return account


@pytest.fixture
async def path(client: AsyncClient, owner: Account) -> str:
    return await create_workspace(client, owner)


async def test_upload_reaches_ready(client: AsyncClient, path: str) -> None:
    response = await upload(client, path)
    assert response.status_code == 202, response.text
    accepted = response.json()
    assert accepted["status"] == "pending" and accepted["searchable"] is False

    # The test transport returns only after background tasks have finished.
    url = f"/documents/{accepted['id']}"
    document = (await client.get(url)).json()
    assert document == {**accepted, "status": "ready", "searchable": True}
    status = (await client.get(f"{url}/status")).json()
    assert status["progress"] == 100 and status["version"] == 1 and status["error"] is None

    page = (await client.get(f"{url}/chunks", params={"page_size": 100})).json()
    assert [item["chunk_index"] for item in page["items"]] == list(range(page["total"]))
    assert "\n\n".join(item["content"] for item in page["items"]) == GUIDE
    assert {item["section_title"] for item in page["items"]} == {"Guide"}
    assert (await client.get(path)).json()["index_version"] == 1
    listing = (await client.get(f"{path}/documents")).json()
    assert listing["items"] == [document] and listing["total"] == 1


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("a.txt", "Просто текст".encode("cp1251")),
        ("a.pdf", make_pdf([[(300, "Page one")], [(300, "Page two")]])),
        ("a.docx", make_docx()),
        ("a.html", b"<h1>Title</h1><p>Text</p>"),
    ],
)
async def test_every_format_is_indexed(
    client: AsyncClient, path: str, name: str, data: bytes
) -> None:
    document_id = (await upload(client, path, name, data)).json()["id"]
    assert (await client.get(f"/documents/{document_id}")).json()["status"] == "ready"
    chunks = (await client.get(f"/documents/{document_id}/chunks")).json()
    assert chunks["total"] >= 1
    if name == "a.pdf":
        assert chunks["items"][0]["page_number"] == 1
        assert chunks["items"][0]["metadata"] == {"page_end": 2}


async def test_response_does_not_wait_for_processing(
    app: FastAPI, client: AsyncClient, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    responded = asyncio.Event()
    run = app.state.ingestion.run

    async def run_after_response(job_id: UUID) -> None:
        # Would time out if the response were sent after the job.
        async with asyncio.timeout(5):
            await responded.wait()
        await run(job_id)

    monkeypatch.setattr(app.state.ingestion, "run", run_after_response)
    send_by_middleware = app.build_middleware_stack()

    async def observed(scope: Any, receive: Any, send: Any) -> None:
        async def observe(message: Any) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                responded.set()

        await send_by_middleware(scope, receive, observe)

    monkeypatch.setattr(app, "middleware_stack", observed)
    response = await upload(client, path)
    assert response.status_code == 202
    assert (await client.get(f"/documents/{response.json()['id']}")).json()["status"] == "ready"


async def test_duplicate_is_scoped_to_workspace(
    client: AsyncClient, owner: Account, path: str
) -> None:
    first = (await upload(client, path)).json()
    duplicate = await upload(client, path, "renamed.md")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_document"
    assert duplicate.json()["error"]["details"] == {"document_id": first["id"]}
    other = await create_workspace(client, owner, "Other")
    assert (await upload(client, other)).status_code == 202


async def test_delete_removes_rows_then_file(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = [
        (await upload(client, path, data=text)).json()["id"] for text in ("First", "Second")
    ]
    rows = await connection.execute(
        select(DocumentVersion.document_id, DocumentVersion.storage_key)
    )
    keys = {row.document_id: row.storage_key for row in rows}
    storage = app.state.storage
    assert await storage.get(keys[UUID(first)]) == b"First"
    assert (await client.delete(f"/documents/{first}")).status_code == 204
    with pytest.raises(StoredFileNotFoundError):
        await storage.get(keys[UUID(first)])
    assert await storage.get(keys[UUID(second)]) == b"Second"

    async def unavailable(prefix: str) -> None:
        raise StorageUnavailableError

    monkeypatch.setattr(storage, "delete_prefix", unavailable)
    assert (await client.delete(f"/documents/{second}")).status_code == 204
    assert (await client.get(f"/documents/{second}")).status_code == 404
    for model in (Document, DocumentVersion, DocumentChunk, IngestionJob):
        assert await connection.scalar(select(func.count()).select_from(model)) == 0
    # Two publications and two deletions.
    assert (await client.get(path)).json()["index_version"] == 4


async def test_workspace_deletion_removes_files(
    app: FastAPI, client: AsyncClient, path: str, connection: AsyncConnection
) -> None:
    await upload(client, path)
    key = await connection.scalar(select(DocumentVersion.storage_key))
    assert (await client.delete(path)).status_code == 204
    assert await connection.scalar(select(func.count()).select_from(Document)) == 0
    with pytest.raises(StoredFileNotFoundError):
        await app.state.storage.get(key)


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("broken.pdf", b"%PDF-1.7\ngarbage", "corrupt_document"),
        ("scan.pdf", make_pdf([[]]), "no_text_layer"),
        ("blank.txt", b" \n ", "empty_document"),
    ],
)
async def test_unreadable_document_fails_with_reason(
    client: AsyncClient, path: str, name: str, data: bytes, code: str, connection: AsyncConnection
) -> None:
    response = await upload(client, path, name, data)
    assert response.status_code == 202
    error = await error_of(client, response.json()["id"])
    assert error["code"] == code and error["message"]
    assert await connection.scalar(select(IngestionJob.attempts)) == 1
    assert (await client.get(f"/documents/{response.json()['id']}/chunks")).json()["total"] == 0


async def test_reindex_applies_new_settings(
    client: AsyncClient, path: str, connection: AsyncConnection
) -> None:
    url = f"/documents/{(await upload(client, path)).json()['id']}"
    before = (await client.get(f"{url}/chunks")).json()["total"]
    settings = {"chunk_size": 32, "chunk_overlap": 0, "chunk_strategy": "fixed"}
    assert (await client.patch(path, json={"settings": settings})).status_code == 200
    response = await client.post(f"{url}/reindex")
    assert response.status_code == 202
    assert response.json()["status"] == "pending" and response.json()["searchable"] is True
    assert (await client.get(f"{url}/status")).json()["version"] == 2
    chunks = (await client.get(f"{url}/chunks")).json()
    assert chunks["total"] > before
    assert max(item["token_count"] for item in chunks["items"]) <= 32
    # Chunks of the previous version are gone.
    stored = await connection.scalar(select(func.count()).select_from(DocumentChunk))
    assert stored == chunks["total"]


async def test_failed_reindex_keeps_published_version(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    monkeypatch: pytest.MonkeyPatch,
    connection: AsyncConnection,
) -> None:
    url = f"/documents/{(await upload(client, path)).json()['id']}"
    before = (await client.get(f"{url}/chunks")).json()

    async def unavailable(key: str) -> bytes:
        raise StorageUnavailableError

    monkeypatch.setattr(app.state.storage, "get", unavailable)
    assert (await client.post(f"{url}/reindex")).status_code == 202
    for _ in range(MAX_ATTEMPTS - 1):
        job_id = await connection.scalar(
            update(IngestionJob)
            .where(IngestionJob.status == JobStatus.PENDING)
            .values(retry_at=func.now())
            .returning(IngestionJob.id)
        )
        assert job_id is not None
        await app.state.ingestion.run(job_id)
    document = (await client.get(url)).json()
    assert document["status"] == "failed" and document["searchable"] is True
    assert (await error_of(client, document["id"]))["code"] == "storage_unavailable"
    assert (await client.get(f"{url}/chunks")).json() == before


async def test_repeated_run_changes_nothing(
    app: FastAPI, client: AsyncClient, path: str, connection: AsyncConnection
) -> None:
    url = f"/documents/{(await upload(client, path)).json()['id']}"
    before = (await client.get(f"{url}/chunks")).json()
    job_id = await connection.scalar(select(IngestionJob.id))
    await app.state.ingestion.run(job_id)
    await app.state.ingestion.run(uuid4())
    assert (await client.get(f"{url}/chunks")).json() == before
    assert (await client.get(path)).json()["index_version"] == 1


async def test_reindex_supersedes_interrupted_job(
    app: FastAPI,
    client: AsyncClient,
    path: str,
    connection: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[UUID] = []

    async def lost(job_id: UUID) -> None:
        started.append(job_id)

    with monkeypatch.context() as patch:
        patch.setattr(app.state.ingestion, "run", lost)
        url = f"/documents/{(await upload(client, path)).json()['id']}"
    assert (await client.get(f"{url}/status")).json()["status"] == "pending"
    await client.post(f"{url}/reindex")
    assert (await client.get(url)).json()["status"] == "ready"
    # A late start of the superseded job must not replace the newer version.
    await app.state.ingestion.run(started[0])
    assert (await client.get(f"{url}/status")).json()["version"] == 2
    statuses = await connection.scalars(
        select(IngestionJob.status).order_by(IngestionJob.created_at)
    )
    assert set(statuses) == {JobStatus.FAILED, JobStatus.READY}


async def test_too_many_chunks_rejected(
    client: AsyncClient, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.rag.ingestion.MAX_CHUNKS", 10)
    settings = {"chunk_size": 4, "chunk_overlap": 0}
    await client.patch(path, json={"settings": settings})
    document_id = (await upload(client, path)).json()["id"]
    assert (await error_of(client, document_id))["code"] == "too_many_chunks"


async def test_size_and_type_limits(client: AsyncClient, path: str) -> None:
    limit = await upload(client, path, "max.txt", b"a " * (MAX_FILE_BYTES // 2 + 1))
    assert limit.status_code == 413
    assert limit.json()["error"]["code"] == "file_too_large"
    for name, data in (("a.exe", b"MZ"), ("fake.pdf", b"text"), ("image.txt", b"\x89PNG\x00")):
        response = await upload(client, path, name, data)
        assert response.status_code == 415, name
    for response in (
        await upload(client, path, "empty.txt", b""),
        await client.post(f"{path}/documents", json={"file": "x"}),
        await client.post(f"{path}/documents", files={"other": ("a.txt", b"text")}),
        await client.post(
            f"{path}/documents", files=[("file", ("a.txt", b"a")), ("file", ("b.txt", b"b"))]
        ),
    ):
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_upload"
    assert (await client.get(f"{path}/documents")).json()["total"] == 0


async def test_oversized_body_is_not_read_to_the_end(client: AsyncClient, path: str) -> None:
    sent = 0

    async def endless() -> Any:
        nonlocal sent
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n'
        while sent < 4 * MAX_FILE_BYTES:
            sent += 1024 * 1024
            yield b"a" * (1024 * 1024)

    response = await client.post(
        f"{path}/documents",
        content=endless(),
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413
    assert sent <= MAX_FILE_BYTES + 2 * 1024 * 1024


@pytest.mark.parametrize(
    ("role", "can_upload", "can_manage"),
    [("viewer", False, False), ("member", True, False), ("admin", True, True)],
)
async def test_document_roles(
    client: AsyncClient, owner: Account, path: str, role: str, can_upload: bool, can_manage: bool
) -> None:
    url = f"/documents/{(await upload(client, path)).json()['id']}"
    user = await sign_up(client, "user@example.com")
    await invite(client, path, owner, user, role)
    client.headers.update(user.headers)
    for address in (f"{path}/documents", url, f"{url}/chunks", f"{url}/status"):
        assert (await client.get(address)).status_code == 200
    forbidden = HTTPStatus.FORBIDDEN
    assert (await upload(client, path, data="New")).status_code == (
        202 if can_upload else forbidden
    )
    assert (await client.post(f"{url}/reindex")).status_code == (202 if can_manage else forbidden)
    assert (await client.delete(url)).status_code == (204 if can_manage else forbidden)


async def test_foreign_document_indistinguishable_from_missing(
    client: AsyncClient, path: str
) -> None:
    document_id = (await upload(client, path)).json()["id"]
    stranger = await sign_up(client, "stranger@example.com")
    client.headers.update(stranger.headers)
    assert (await upload(client, path, data="Mine")).status_code == 404
    assert (await client.get(f"{path}/documents")).status_code == 404
    for url in (f"/documents/{document_id}", f"/documents/{uuid4()}"):
        for response in (
            await client.get(url),
            await client.get(f"{url}/chunks"),
            await client.get(f"{url}/status"),
            await client.post(f"{url}/reindex"),
            await client.delete(url),
        ):
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "document_not_found"
