import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app, lifespan
from tests.database import temporary_database
from tests.integration.helpers import create_workspace, invite, sign_up

pytestmark = pytest.mark.integration


@pytest.fixture
def isolated_db(db_settings: Settings) -> Iterator[Settings]:
    # Concurrent requests need independent commits. Clone the migrated database per test.
    with temporary_database(template=db_settings.postgres_db) as settings:
        yield settings


@pytest.fixture
async def concurrent_app(isolated_db: Settings) -> AsyncIterator[FastAPI]:
    app = create_app(isolated_db)
    async with lifespan(app):
        yield app


@pytest.fixture
async def concurrent_client(concurrent_app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(concurrent_app), base_url="http://test/api/v1"
    ) as client:
        yield client


async def test_two_refresh_requests_revoke_the_winning_pair(concurrent_client: AsyncClient) -> None:
    client = concurrent_client
    user = await sign_up(client)
    responses = await asyncio.gather(
        *(client.post("/auth/refresh", json={"refresh_token": user.refresh}) for _ in range(2))
    )
    assert sorted(response.status_code for response in responses) == [200, 401]
    pair = next(response.json() for response in responses if response.status_code == 200)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {pair['access_token']}"})
    assert me.status_code == 401
    replay = await client.post("/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert replay.status_code == 401


async def test_concurrent_demotions_preserve_an_owner(concurrent_client: AsyncClient) -> None:
    client = concurrent_client
    first = await sign_up(client)
    second = await sign_up(client, "second@example.com")
    path = await create_workspace(client, first)
    await invite(client, path, first, second, "owner")
    responses = await asyncio.gather(
        *(
            client.patch(f"{path}/members/{user.id}", headers=user.headers, json={"role": "admin"})
            for user in (first, second)
        )
    )
    assert sorted(response.status_code for response in responses) == [200, 409]
    members = await client.get(f"{path}/members", headers=first.headers)
    assert sorted(item["role"] for item in members.json()["items"]) == ["admin", "owner"]


async def test_same_file_uploaded_at_once(concurrent_client: AsyncClient) -> None:
    client = concurrent_client
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    responses = await asyncio.gather(
        *(
            client.post(f"{path}/documents", files={"file": ("a.txt", b"Same text")})
            for _ in range(4)
        )
    )
    assert sorted(response.status_code for response in responses) == [202, 409, 409, 409]
    (document,) = (await client.get(f"{path}/documents")).json()["items"]
    assert document["status"] == "ready"
    for response in responses:
        if response.status_code == 409:
            assert response.json()["error"]["details"] == {"document_id": document["id"]}
    # Deleting the workspace also removes the file from the shared bucket.
    assert (await client.delete(path)).status_code == 204


@pytest.mark.parametrize("action", ["reindex", "delete"])
async def test_document_changed_during_processing(
    concurrent_app: FastAPI,
    concurrent_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    client = concurrent_client
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    storage = concurrent_app.state.storage
    original_get = storage.get
    reading, resume = asyncio.Event(), asyncio.Event()

    async def paused_get(key: str) -> Any:
        data = await original_get(key)
        reading.set()
        await resume.wait()
        return data

    monkeypatch.setattr(storage, "get", paused_get)
    async with asyncio.timeout(20):
        upload = asyncio.create_task(
            client.post(f"{path}/documents", files={"file": ("a.txt", b"Text")})
        )
        await reading.wait()
        (document,) = (await client.get(f"{path}/documents")).json()["items"]
        assert document["status"] == "extracting"
        url = f"/documents/{document['id']}"
        if action == "delete":
            assert (await client.delete(url)).status_code == 204
            resume.set()
            assert (await upload).status_code == 202
            assert (await client.get(url)).status_code == 404
            return
        reading.clear()
        reindex = asyncio.create_task(client.post(f"{url}/reindex"))
        await reading.wait()
        resume.set()
        assert [(await task).status_code for task in (upload, reindex)] == [202, 202]
        status = (await client.get(f"{url}/status")).json()
        assert (status["version"], status["status"]) == (2, "ready")
        # The superseded job published nothing.
        assert (await client.get(path)).json()["index_version"] == 1
        assert (await client.delete(path)).status_code == 204
