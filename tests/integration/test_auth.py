from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from argon2 import extract_parameters
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core import security
from app.modules.auth.models import RefreshToken, User
from tests.integration.helpers import PASSWORD, sign_up

pytestmark = pytest.mark.integration


async def test_auth_lifecycle(client: AsyncClient, connection: AsyncConnection) -> None:
    user = await sign_up(client, "Alice@Example.com")
    me = await client.get("/auth/me", headers=user.headers)
    assert me.status_code == 200
    assert me.json() == {
        "id": user.id,
        "email": "alice@example.com",
        "email_verified": False,
        "created_at": me.json()["created_at"],
    }
    password_hash = await connection.scalar(select(User.password_hash))
    assert password_hash and password_hash.startswith("$argon2id$")
    assert await security.verify_password(password_hash, PASSWORD)
    assert await connection.scalar(select(RefreshToken.token_hash)) == security.token_digest(
        user.refresh
    )
    duplicate = await client.post(
        "/auth/register", json={"email": "alice@example.com", "password": PASSWORD}
    )
    assert duplicate.status_code == 409
    for _ in range(2):
        logout = await client.post("/auth/logout", json={"refresh_token": user.refresh})
        assert logout.status_code == 204 and not logout.content
    assert (await client.get("/auth/me", headers=user.headers)).status_code == 401
    assert (
        await client.post("/auth/refresh", json={"refresh_token": user.refresh})
    ).status_code == 401


async def test_login_failures_have_same_cost_and_response(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await sign_up(client)
    verify = AsyncMock(wraps=security.verify_password)
    monkeypatch.setattr(security, "verify_password", verify)
    errors = []
    for email in (user.email, "unknown@example.com"):
        response = await client.post(
            "/auth/login", json={"email": email, "password": "invalid-password"}
        )
        assert response.status_code == 401
        error = response.json()["error"]
        error.pop("request_id")
        errors.append(error)
    assert errors[0] == errors[1]
    assert verify.await_count == 2
    known, unknown = (call.args[0] for call in verify.await_args_list)
    assert known != unknown
    assert extract_parameters(known) == extract_parameters(unknown)


async def test_refresh_rotates_without_extending_family_lifetime(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    user = await sign_up(client)
    response = await client.post("/auth/refresh", json={"refresh_token": user.refresh})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    pair = response.json()
    assert pair["access_token"] != user.access
    assert pair["refresh_token"] != user.refresh
    assert pair["expires_in"] == 900
    rows = (await connection.execute(select(RefreshToken))).all()
    assert len(rows) == 2
    assert rows[0].family_id == rows[1].family_id
    assert rows[0].expires_at == rows[1].expires_at
    active = [row.token_hash for row in rows if row.revoked_at is None]
    assert active == [security.token_digest(pair["refresh_token"])]


async def test_refresh_replay_revokes_only_that_family(client: AsyncClient) -> None:
    user = await sign_up(client)
    other = await client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
    first = await client.post("/auth/refresh", json={"refresh_token": user.refresh})
    second = await client.post(
        "/auth/refresh", json={"refresh_token": first.json()["refresh_token"]}
    )
    assert second.status_code == 200
    for token in (user.refresh, second.json()["refresh_token"]):
        response = await client.post("/auth/refresh", json={"refresh_token": token})
        assert response.status_code == 401
    assert (await client.get("/auth/me", headers=user.headers)).status_code == 401
    valid = await client.post(
        "/auth/refresh", json={"refresh_token": other.json()["refresh_token"]}
    )
    assert valid.status_code == 200


async def test_expired_refresh_cannot_rotate(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    user = await sign_up(client)
    await connection.execute(
        update(RefreshToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    response = await client.post("/auth/refresh", json={"refresh_token": user.refresh})
    assert response.status_code == 401
