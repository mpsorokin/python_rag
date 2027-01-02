"""Invitations, verified addresses, blocking and the audit log."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.modules.audit import service as audit
from app.modules.audit.models import AuditEvent
from app.modules.invitations.models import Invitation
from app.modules.workspaces import service as workspaces
from scripts import accounts
from tests.integration.helpers import (
    OUTBOX,
    PASSWORD,
    Account,
    create_workspace,
    invite,
    sign_up,
    upload,
    verify,
)

pytestmark = pytest.mark.integration


async def send(client: AsyncClient, path: str, by: Account, email: str, role: str) -> str:
    response = await client.post(
        f"{path}/invitations", headers=by.headers, json={"email": email, "role": role}
    )
    assert response.status_code == 201, response.text
    # Whoever invites must not be able to confirm the address instead of its owner.
    assert OUTBOX.tokens[email] not in response.text
    return OUTBOX.tokens[email]


async def accept(client: AsyncClient, account: Account, token: str) -> int:
    response = await client.post(
        "/auth/invitations/accept", headers=account.headers, json={"token": token}
    )
    return response.status_code


async def test_closed_registration(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"registration": "invitation"})
    body = {"email": "first@example.com", "password": PASSWORD}
    refused = await client.post("/auth/register", json=body)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "invitation_required"
    async with app.state.session_factory.begin() as session:
        token = await accounts.invite(session, "first@example.com")
    assert token not in str((await connection.execute(select(Invitation.__table__))).all())
    for wrong in (
        {**body, "invitation": "unknown"},
        {**body, "email": "other@example.com", "invitation": token},
    ):
        response = await client.post("/auth/register", json=wrong)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_invitation"
    created = await client.post("/auth/register", json={**body, "invitation": token})
    assert created.status_code == 201 and created.json()["email_verified"]
    again = await client.post("/auth/register", json={**body, "invitation": token})
    assert again.status_code == 400


async def test_invitation_grants_the_role_once(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    path = await create_workspace(client, owner)
    url = f"{path}/invitations"
    old = await send(client, path, owner, "new@example.com", "viewer")
    token = await send(client, path, owner, "new@example.com", "member")
    (pending,) = (await client.get(url, headers=owner.headers)).json()["items"]
    assert pending["role"] == "member" and "token" not in pending
    body = {"email": "new@example.com", "password": PASSWORD, "invitation": token}
    # The newer invitation replaced the first one.
    assert (await client.post("/auth/register", json=body | {"invitation": old})).status_code == 400
    assert (await client.post("/auth/register", json=body)).status_code == 201
    login = await client.post("/auth/login", json={k: body[k] for k in ("email", "password")})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get(path, headers=headers)).json()["role"] == "member"
    assert (await client.get(url, headers=owner.headers)).json()["items"] == []
    member = {"email": "new@example.com", "role": "admin"}
    assert (await client.post(url, headers=owner.headers, json=member)).status_code == 409

    expired = await send(client, path, owner, "late@example.com", "viewer")
    await connection.execute(
        update(Invitation)
        .where(Invitation.email == "late@example.com")
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    late = await sign_up(client, "late@example.com")
    assert await accept(client, late, expired) == 400

    revoked = await send(client, path, owner, "late@example.com", "viewer")
    (pending,) = (await client.get(url, headers=owner.headers)).json()["items"]
    assert (await client.delete(f"{url}/{pending['id']}", headers=owner.headers)).status_code == 204
    assert await accept(client, late, revoked) == 400
    assert (await client.get("/auth/me", headers=late.headers)).json()["email_verified"] is False


async def test_acceptance_checks_the_inviter_again(client: AsyncClient) -> None:
    owner = await sign_up(client)
    admin = await sign_up(client, "admin@example.com")
    guest = await sign_up(client, "guest@example.com")
    path = await create_workspace(client, owner)
    await invite(client, path, owner, admin, "admin")
    refused = await client.post(
        f"{path}/invitations",
        headers=admin.headers,
        json={"email": guest.email, "role": "owner"},
    )
    assert refused.status_code == 403
    token = await send(client, path, admin, guest.email, "viewer")
    url = f"{path}/members/{admin.id}"
    await client.patch(url, headers=owner.headers, json={"role": "member"})
    assert await accept(client, guest, token) == 400
    assert (await client.get(path, headers=guest.headers)).status_code == 404
    # The refusal did not spend the token.
    await client.patch(url, headers=owner.headers, json={"role": "admin"})
    assert await accept(client, guest, token) == 204
    assert (await client.get(path, headers=guest.headers)).json()["role"] == "viewer"


async def test_two_tabs_accept_one_invitation(concurrent_client: AsyncClient) -> None:
    client = concurrent_client
    owner = await sign_up(client)
    guest = await sign_up(client, "guest@example.com")
    path = await create_workspace(client, owner)
    token = await send(client, path, owner, guest.email, "viewer")
    results = await asyncio.gather(*(accept(client, guest, token) for _ in range(2)))
    assert sorted(results) == [204, 400]
    members = (await client.get(f"{path}/members", headers=owner.headers)).json()
    assert members["total"] == 2
    events = (await client.get(f"{path}/audit", headers=owner.headers)).json()["items"]
    assert [item["action"] for item in events].count("member.join") == 1


async def test_only_verified_addresses_get_rights(client: AsyncClient) -> None:
    """Somebody registered a foreign address first. Its owner takes the account over."""
    owner = await sign_up(client)
    squatter = await sign_up(client, "victim@example.com")
    path = await create_workspace(client, owner)
    member = {"email": squatter.email, "role": "viewer"}
    refused = await client.post(f"{path}/members", headers=owner.headers, json=member)
    assert refused.status_code == 404
    assert refused.json()["error"]["code"] == "member_not_found"

    token = await send(client, path, owner, squatter.email, "viewer")
    body = {"email": squatter.email, "password": "password-of-the-owner", "invitation": token}
    assert (await client.post("/auth/register", json=body)).status_code == 201
    assert (await client.get("/auth/me", headers=squatter.headers)).status_code == 401
    stolen = await client.post("/auth/login", json={"email": squatter.email, "password": PASSWORD})
    assert stolen.status_code == 401
    del body["invitation"]
    assert (await client.post("/auth/login", json=body)).status_code == 200


async def test_verified_account_keeps_its_password(app: FastAPI, client: AsyncClient) -> None:
    user = await sign_up(client)
    await verify(client, user)
    async with app.state.session_factory.begin() as session:
        token = await accounts.invite(session, user.email)
    body = {"email": user.email, "password": "another-password", "invitation": token}
    assert (await client.post("/auth/register", json=body)).status_code == 409
    assert (await client.get("/auth/me", headers=user.headers)).status_code == 200


async def test_without_mail_nobody_receives_a_token(app: FastAPI, client: AsyncClient) -> None:
    owner = await sign_up(client)
    path = await create_workspace(client, owner)
    app.state.mailer = None
    for url, body in (
        ("/auth/verification", None),
        (f"{path}/invitations", {"email": "a@example.com"}),
    ):
        response = await client.post(url, headers=owner.headers, json=body)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "mail_unavailable"


async def test_block_ends_sessions_and_keeps_an_owner(
    app: FastAPI, client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    heir = await sign_up(client, "heir@example.com")
    path = await create_workspace(client, owner)
    sessions = app.state.session_factory

    async def block(transfer_to: str | None = None) -> None:
        async with sessions.begin() as session:
            await accounts.block(session, owner.email, transfer_to)

    with pytest.raises(accounts.OperatorError, match="only active owner"):
        await block()
    with pytest.raises(accounts.OperatorError, match="verified"):
        await block(heir.email)
    assert (await client.get("/auth/me", headers=owner.headers)).status_code == 200
    await verify(client, heir)
    await block(heir.email)

    async def rejected() -> list[int]:
        body = {"email": owner.email, "password": PASSWORD}
        return [
            (await client.get("/auth/me", headers=owner.headers)).status_code,
            (await client.post("/auth/refresh", json={"refresh_token": owner.refresh})).status_code,
            (await client.post("/auth/login", json=body)).status_code,
        ]

    assert await rejected() == [401, 401, 401]
    assert (await client.get(path, headers=heir.headers)).json()["role"] == "owner"
    async with sessions.begin() as session:
        await accounts.unblock(session, owner.email)
    # The old sessions stay revoked. Only a new login works.
    assert await rejected() == [401, 401, 200]

    # A blocked owner does not count as the remaining one.
    url = f"{path}/members"
    await client.patch(f"{url}/{owner.id}", headers=heir.headers, json={"role": "owner"})
    await block()
    last = await client.patch(f"{url}/{heir.id}", headers=heir.headers, json={"role": "member"})
    assert last.json()["error"]["code"] == "last_owner"
    events = (await connection.execute(select(AuditEvent.__table__))).mappings().all()
    assert [row["object_id"] for row in events if row["action"] == "user.block"] == [
        UUID(owner.id)
    ] * 2


async def test_audit_names_the_actor_of_a_role_change(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(client)
    member = await sign_up(client, "member@example.com")
    path = await create_workspace(client, owner)
    await invite(client, path, owner, member, "viewer")
    url = f"{path}/members/{member.id}"

    async def find(response: Any) -> list[dict[str, Any]]:
        params = {"request_id": response.headers["X-Request-ID"]}
        page = await client.get(f"{path}/audit", headers=owner.headers, params=params)
        assert page.status_code == 200, page.text
        items: list[dict[str, Any]] = page.json()["items"]
        return items

    changed = await client.patch(url, headers=owner.headers, json={"role": "admin"})
    (event,) = await find(changed)
    assert (event["action"], event["result"]) == ("member.role", "success")
    assert (event["actor_id"], event["object_id"]) == (owner.id, member.id)
    assert event["details"] == {"previous": "viewer", "role": "admin"}

    own = f"{path}/members/{owner.id}"
    for response, actor in (
        (await client.patch(own, headers=owner.headers, json={"role": "viewer"}), owner),
        (await client.patch(own, headers=member.headers, json={"role": "viewer"}), member),
        (await client.delete(path, headers=member.headers), member),
    ):
        (event,) = await find(response)
        assert (event["result"], event["actor_id"]) == ("denied", actor.id)
    # Only an owner reads the log. Outsiders cannot write to it either.
    assert (await client.get(f"{path}/audit", headers=member.headers)).status_code == 403
    outsider = await sign_up(client, "outsider@example.com")
    assert await find(await client.delete(path, headers=outsider.headers)) == []

    original = audit.record

    async def fail(*args: Any, **values: Any) -> None:
        await original(*args, **values)
        raise RuntimeError("after the event")

    with monkeypatch.context() as patch:
        patch.setattr(workspaces, "record", fail)
        failed = await client.patch(url, headers=owner.headers, json={"role": "viewer"})
    assert failed.status_code == 500 and await find(failed) == []
    events = (await client.get(f"{path}/audit", headers=owner.headers)).json()["items"]
    assert [
        e["details"] for e in events if (e["action"], e["result"]) == ("member.role", "success")
    ] == [{"previous": "viewer", "role": "admin"}]


async def test_audit_outlives_the_workspace_and_holds_no_text(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    owner = await sign_up(client)
    client.headers.update(owner.headers)
    path = await create_workspace(client, owner, "Secret project")
    token = await send(client, path, owner, "guest@example.com", "viewer")
    document = await upload(client, path, "confidential text", "salaries.txt")
    settings = {"daily_budget_usd": 1.5, "data_recipients": ["openai"]}
    patch = {
        "name": "New secret",
        "settings": {"daily_budget_usd": 1.5},
        "data_recipients": ["openai"],
    }
    assert (await client.patch(path, json=patch)).status_code == 200
    assert (await client.delete(f"/documents/{document}")).status_code == 204
    chat = (await client.post(f"{path}/conversations")).json()["id"]
    assert (await client.delete(f"/conversations/{chat}")).status_code == 204
    assert (await client.delete(path)).status_code == 204

    space = UUID(path.split("/")[-1])
    table = AuditEvent.__table__
    rows = (await connection.execute(select(table).where(table.c.workspace_id == space))).mappings()
    events = {row["action"]: row for row in rows}
    assert events.keys() == {
        "workspace.create",
        "invitation.create",
        "workspace.update",
        "document.delete",
        "conversation.delete",
        "workspace.delete",
    }
    assert events["workspace.update"]["details"]["changes"] == settings | {"name": "changed"}
    assert events["document.delete"]["object_id"] == UUID(document)
    rendered = str([dict(row) for row in events.values()])
    for private in ("ecret", "confidential", "salaries", "example.com", token):
        assert private not in rendered
