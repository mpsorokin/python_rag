import httpx
import httpx2
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import ApiSettings
from app.main import create_app

# Section 9 and the additional member, chat and evaluation operations.
ROUTES = {
    "/auth/register": "post",
    "/auth/login": "post",
    "/auth/logout": "post",
    "/auth/refresh": "post",
    "/auth/me": "get",
    "/auth/verification": "post",
    "/auth/invitations/accept": "post",
    "/workspaces": "get post",
    "/workspaces/{workspace_id}": "get patch delete",
    "/workspaces/{workspace_id}/members": "get post",
    "/workspaces/{workspace_id}/members/{user_id}": "patch delete",
    "/workspaces/{workspace_id}/invitations": "get post",
    "/workspaces/{workspace_id}/invitations/{invitation_id}": "delete",
    "/workspaces/{workspace_id}/audit": "get",
    "/workspaces/{workspace_id}/documents": "get post",
    "/workspaces/{workspace_id}/documents/import": "post",
    "/documents/{document_id}": "get delete",
    "/documents/{document_id}/status": "get",
    "/documents/{document_id}/chunks": "get",
    "/documents/{document_id}/image": "get",
    "/documents/{document_id}/reindex": "post",
    "/workspaces/{workspace_id}/search": "post",
    "/workspaces/{workspace_id}/sql": "post",
    "/workspaces/{workspace_id}/retrieve": "post",
    "/workspaces/{workspace_id}/ask": "post",
    "/workspaces/{workspace_id}/ask/stream": "post",
    "/workspaces/{workspace_id}/conversations": "get post",
    "/conversations/{conversation_id}": "patch delete",
    "/conversations/{conversation_id}/messages": "get post",
    "/conversations/{conversation_id}/messages/stream": "post",
    "/messages/{message_id}/regenerate": "post",
    "/messages/{message_id}/feedback": "post",
    "/messages/{message_id}/review": "post",
    "/workspaces/{workspace_id}/analytics": "get",
    "/workspaces/{workspace_id}/usage": "get",
    "/workspaces/{workspace_id}/evaluations": "post",
    "/evaluations/{run_id}": "get",
}


async def test_public_contract(fake_settings: ApiSettings) -> None:
    app = create_app(fake_settings)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        assert (await client.get("/docs")).status_code == 200
        for asset in ("", "lab.js", "lab.css"):
            assert (await client.get("/search-lab/" + asset)).status_code == 200
        schema = (await client.get("/openapi.json")).raise_for_status().json()
    expected = {f"/api/v1{path}": methods for path, methods in ROUTES.items()}
    expected.update({"/metrics": "get", "/health/live": "get", "/health/ready": "get"})
    paths = schema["paths"]
    assert paths.keys() == expected.keys()
    for path, methods in expected.items():
        assert set(paths[path]) == set(methods.split())
        for operation in paths[path].values():
            assert operation["description"]
            responses = operation["responses"]
            assert "500" in responses
            if path.startswith("/api/"):
                assert "Пример" in operation["description"]
                assert {"422", "429"} <= responses.keys()
                if "security" in operation:
                    assert "401" in responses
            if path.endswith("/stream"):
                assert set(responses["200"]["content"]) == {"text/event-stream"}
            for code, response in responses.items():
                if int(code) >= 400 and (path, code) != ("/health/ready", "503"):
                    assert set(response["content"]) == {"application/json"}
                    error = response["content"]["application/json"]
                    assert error["schema"]["$ref"] == "#/components/schemas/ErrorResponse"
                    assert error["example"]["error"]["code"]


@pytest.mark.parametrize("client_class", [httpx.AsyncClient, httpx2.AsyncClient])
async def test_network_guard(
    client_class: type[httpx.AsyncClient] | type[httpx2.AsyncClient],
) -> None:
    async with client_class() as client:
        with pytest.raises(AssertionError, match="External HTTP disabled"):
            await client.get("https://provider.invalid/v1")


@pytest.mark.parametrize(
    "key", ["jwt_secret", "postgres_password", "redis_password", "s3_access_key", "s3_secret_key"]
)
def test_production_rejects_development_credentials(fake_settings: ApiSettings, key: str) -> None:
    values = fake_settings.model_dump()
    values.update(environment="production", openai_api_key="test-key", embedding_provider="openai")
    values[key] = "local-dev-only-replace-this-key-before-deploying"
    with pytest.raises(ValidationError, match=key.upper()):
        ApiSettings.model_validate(values)
