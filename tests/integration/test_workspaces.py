from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.modules.workspaces.models import WorkspaceMember
from tests.integration.helpers import create_workspace, invite, sign_up

pytestmark = pytest.mark.integration


async def test_workspace_crud_and_settings_merge(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner)
    workspace = (await client.get(path)).json()
    assert workspace["name"] == "Docs"
    assert workspace["role"] == "owner"
    assert workspace["index_version"] == 0
    assert workspace["embedding_model"] == "text-embedding-3-small"
    update = await client.patch(
        path, json={"name": "  Updated  ", "settings": {"chunk_size": 128, "context_top_k": 2}}
    )
    assert update.status_code == 200
    assert update.json()["name"] == "Updated"
    assert update.json()["settings"] == {
        **workspace["settings"],
        "chunk_size": 128,
        "context_top_k": 2,
    }
    for invalid in (
        {"settings": {"chunk_overlap": 128}},
        {"settings": {"retrieval_top_k": 1}},
        {"settings": {"context_top_k": None}},
        {"name": "  "},
        {"embedding_model": "different"},
        {"index_version": 1},
        {},
    ):
        response = await client.patch(path, json=invalid)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "validation_error"
    assert (await client.get(path)).json() == update.json()
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(path)).status_code == 404
    assert (
        await connection.scalar(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == UUID(workspace["id"])
            )
        )
        is None
    )


async def test_pagination_for_workspaces_and_members(client: AsyncClient) -> None:
    owner = await sign_up(client)
    member = await sign_up(client, "member@example.com")
    path = await create_workspace(client, owner)
    await create_workspace(client, owner, "More documents")
    await invite(client, path, owner, member, "viewer")
    for url, key in (("/workspaces", "id"), (f"{path}/members", "user_id")):
        identifiers: set[str] = set()
        for number in (1, 2, 3):
            page = await client.get(
                url, params={"page_size": 1, "page": number}, headers=owner.headers
            )
            assert page.status_code == 200, page.text
            data = page.json()
            assert data["page"] == number and data["page_size"] == 1
            assert data["total"] == 2
            assert len(data["items"]) == (1 if number <= 2 else 0)
            identifiers.update(item[key] for item in data["items"])
        assert len(identifiers) == 2
        for params in ({"page": 0}, {"page_size": 101}):
            assert (await client.get(url, params=params, headers=owner.headers)).status_code == 422
    visible = (await client.get("/workspaces", headers=member.headers)).json()
    assert visible["total"] == 1
    assert visible["items"][0]["role"] == "viewer"


async def test_last_owner_cannot_be_removed_or_demoted(client: AsyncClient) -> None:
    owner = await sign_up(client)
    another = await sign_up(client, "another@example.com")
    path = await create_workspace(client, owner)
    url = f"{path}/members/{owner.id}"
    for response in (
        await client.patch(url, headers=owner.headers, json={"role": "admin"}),
        await client.delete(url, headers=owner.headers),
    ):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "last_owner"
    await invite(client, path, owner, another, "owner")
    assert (await client.delete(url, headers=owner.headers)).status_code == 204
    assert (await client.get(path, headers=owner.headers)).status_code == 404
    assert (await client.get(path, headers=another.headers)).json()["role"] == "owner"


async def test_admin_manages_members_but_cannot_manage_owners(client: AsyncClient) -> None:
    owner = await sign_up(client)
    admin = await sign_up(client, "admin@example.com")
    member = await sign_up(client, "member@example.com")
    path = await create_workspace(client, owner)
    await invite(client, path, owner, admin, "admin")
    client.headers.update(admin.headers)
    url = f"{path}/members"
    assert (
        await client.post(url, json={"role": "owner", "email": member.email})
    ).status_code == 403
    assert (await client.post(url, json={"email": "missing@example.com"})).status_code == 404
    await invite(client, path, admin, member, "member")
    assert (await client.post(url, json={"email": member.email})).status_code == 409
    assert (await client.patch(f"{url}/{admin.id}", json={"role": "owner"})).status_code == 403
    assert (await client.patch(f"{url}/{owner.id}", json={"role": "admin"})).status_code == 403
    assert (await client.delete(f"{url}/{owner.id}")).status_code == 403
    assert (await client.patch(path, json={"name": "Forbidden"})).status_code == 403
    assert (await client.delete(path)).status_code == 403
    change = await client.patch(f"{url}/{member.id}", json={"role": "viewer"})
    assert change.status_code == 200
    assert (await client.get(path, headers=member.headers)).json()["role"] == "viewer"
    assert (await client.delete(f"{url}/{member.id}")).status_code == 204
    assert (await client.get(path, headers=member.headers)).status_code == 404
