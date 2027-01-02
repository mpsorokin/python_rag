from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.db import rls
from scripts.init_roles import grant_roles
from tests.integration.helpers import create_workspace, invite, sign_up, upload

pytestmark = pytest.mark.integration


async def test_unfiltered_sql_is_restricted(
    app: FastAPI, connection: AsyncConnection, client: AsyncClient
) -> None:
    # Roll back the role and grants with the test's outer transaction.
    await grant_roles(connection)
    owner = await sign_up(client)
    outsider = await sign_up(client, "other@example.com")
    client.headers.update(owner.headers)
    first = await create_workspace(client, owner)
    second = await create_workspace(client, owner)
    await upload(client, first, "first")
    await upload(client, second, "second")
    await invite(client, first, owner, outsider, "viewer")
    first_id, second_id = first.split("/")[-1], second.split("/")[-1]
    async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint") as session:
        for actor, space, expected in (
            (owner, first_id, ["first"]),
            (outsider, "", ["first"]),
            (outsider, second_id, []),
        ):
            token = rls.identity.set(None)
            try:
                await rls.authenticate(session, UUID(actor.id), space)
                assert (
                    list(await session.scalars(text("SELECT content FROM document_chunks")))
                    == expected
                )
                if not expected:
                    with pytest.raises(DBAPIError, match="row-level security"):
                        await session.execute(
                            text(
                                "INSERT INTO workspace_members (workspace_id, user_id, role) "
                                "VALUES (:id, :user, 'owner')"
                            ),
                            {"id": UUID(second_id), "user": UUID(actor.id)},
                        )
            finally:
                await session.rollback()
                rls.identity.reset(token)
        assert await session.scalar(text("SELECT count(*) FROM document_chunks")) == 2

    app.state.settings.request_rls = True
    try:
        path = await create_workspace(client, owner)
        # A commit in this fixture releases a savepoint, not the outer transaction.
        await connection.execute(text("RESET ROLE"))
        assert (await client.get(path, headers=outsider.headers)).status_code == 404
        assert (await client.get(path)).status_code == 200
    finally:
        app.state.settings.request_rls = False
