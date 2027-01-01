import asyncio
from collections.abc import AsyncIterator, Iterator

import pytest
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
async def concurrent_client(isolated_db: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(isolated_db)
    async with (
        lifespan(app),
        AsyncClient(transport=ASGITransport(app), base_url="http://test/api/v1") as client,
    ):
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
