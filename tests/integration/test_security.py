from uuid import uuid4

import jwt
import pytest
from httpx import AsyncClient

from app.core.config import ApiSettings
from tests.integration.helpers import create_workspace, invite, sign_up

pytestmark = pytest.mark.integration


async def test_foreign_workspace_indistinguishable_from_missing(client: AsyncClient) -> None:
    owner = await sign_up(client)
    stranger = await sign_up(client, "other@example.com")
    path = await create_workspace(client, owner)
    client.headers.update(stranger.headers)
    assert (await client.get("/workspaces")).json()["total"] == 0
    for url in (path, f"/workspaces/{uuid4()}"):
        for response in (
            await client.get(url),
            await client.patch(url, json={"name": "Mine"}),
            await client.delete(url),
            await client.get(f"{url}/members"),
            await client.post(f"{url}/members", json={"email": stranger.email}),
            await client.patch(f"{url}/members/{owner.id}", json={"role": "viewer"}),
            await client.delete(f"{url}/members/{owner.id}"),
        ):
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "workspace_not_found"
    assert (await client.get(path, headers=owner.headers)).json()["name"] == "Docs"


@pytest.mark.parametrize("role", ["viewer", "member"])
async def test_read_only_workspace_access(client: AsyncClient, role: str) -> None:
    owner = await sign_up(client)
    reader = await sign_up(client, "reader@example.com")
    path = await create_workspace(client, owner)
    await invite(client, path, owner, reader, role)
    client.headers.update(reader.headers)
    assert (await client.get(path)).status_code == 200
    for response in (
        await client.patch(path, json={"settings": {"chunk_size": 1024}}),
        await client.delete(path),
        await client.get(f"{path}/members"),
        await client.post(f"{path}/members", json={"email": reader.email}),
        await client.patch(f"{path}/members/{reader.id}", json={"role": "owner"}),
        await client.delete(f"{path}/members/{owner.id}"),
    ):
        assert response.status_code == 403
    assert (await client.get(path)).json()["role"] == role


async def test_unsigned_forged_and_expired_jwt_rejected(
    client: AsyncClient, db_settings: ApiSettings
) -> None:
    user = await sign_up(client)
    key = db_settings.jwt_secret.get_secret_value()
    claims = jwt.decode(user.access, key, algorithms=["HS256"])
    assert (await client.get("/auth/me")).status_code == 401
    for token in (
        "invalid",
        jwt.encode(claims, "", algorithm="none"),
        jwt.encode(claims, "wrong-key" * 8, algorithm="HS256"),
        jwt.encode(claims, key, algorithm="HS384"),
        jwt.encode({**claims, "exp": 0}, key, algorithm="HS256"),
        jwt.encode({**claims, "sid": str(uuid4())}, key, algorithm="HS256"),
    ):
        response = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_password_and_refresh_never_echoed_on_validation_error(client: AsyncClient) -> None:
    for url, body in (
        ("/auth/register", {"email": "bad", "password": "p4ssXYZ"}),
        ("/auth/refresh", {"refresh_token": "x" * 257}),
    ):
        response = await client.post(url, json=body)
        assert response.status_code == 422
        assert "p4ssXYZ" not in response.text and "xxxx" not in response.text
