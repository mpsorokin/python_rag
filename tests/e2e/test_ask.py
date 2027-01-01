"""User journeys through the API with the offline embedding and answer models."""

import pytest
from httpx import AsyncClient

from tests.integration.helpers import create_workspace, sign_up, upload

pytestmark = pytest.mark.integration

GUIDE = """# Authentication

## Access tokens

Access tokens expire after 15 minutes. Clients renew them with a refresh token.

## Passwords

Passwords contain at least 8 characters.
"""


async def test_upload_then_get_an_answer_with_its_source(client: AsyncClient) -> None:
    user = await sign_up(client, "reader@example.com")
    client.headers.update(user.headers)
    path = await create_workspace(client, user)
    document = await upload(client, path, GUIDE, "authentication.md")

    response = await client.post(f"{path}/ask", json={"question": "When do access tokens expire?"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "answered"
    (source,) = body["sources"]
    assert body["answer"] == f"Access tokens expire after 15 minutes. [{source['source_id']}]"
    assert source["document_id"] == document
    assert source["section"] == "Authentication > Access tokens"
    assert "expire after 15 minutes" in source["excerpt"]
    assert body["usage"]["input_tokens"] > 0


async def test_question_without_an_answer_is_refused(client: AsyncClient) -> None:
    user = await sign_up(client, "reader@example.com")
    client.headers.update(user.headers)
    path = await create_workspace(client, user)
    await upload(client, path, GUIDE, "authentication.md")

    response = await client.post(f"{path}/ask", json={"question": "Кто победил в конкурсе?"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "insufficient_context"
    assert body["sources"] == []
    assert body["answer"] == "В документах недостаточно информации для ответа на этот вопрос."
