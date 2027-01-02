from uuid import uuid4

import jwt
import pytest

from app.core.config import ApiSettings
from app.core.security import AccessClaims, create_access_token, decode_access_token
from app.main import create_app


def test_access_token_lifetime_and_unique_id(fake_settings: ApiSettings) -> None:
    secret = fake_settings.jwt_secret
    user_id, family_id = uuid4(), uuid4()
    first, second = (create_access_token(user_id, family_id, secret) for _ in range(2))
    payload = jwt.decode(first, secret.get_secret_value(), algorithms=["HS256"])
    assert payload["exp"] - payload["iat"] == 900
    assert payload["sub"] == str(user_id)
    assert (
        payload["jti"] != jwt.decode(second, secret.get_secret_value(), algorithms=["HS256"])["jti"]
    )
    assert decode_access_token(first, secret) == AccessClaims(user_id, family_id)


@pytest.mark.parametrize("claim", ["sub", "exp", "jti", "iat", "sid"])
def test_required_claims(fake_settings: ApiSettings, claim: str) -> None:
    secret = fake_settings.jwt_secret
    token = create_access_token(uuid4(), uuid4(), secret)
    payload = jwt.decode(token, secret.get_secret_value(), algorithms=["HS256"])
    del payload[claim]
    invalid = jwt.encode(payload, secret.get_secret_value(), algorithm="HS256")
    assert decode_access_token(invalid, secret) is None


def test_openapi_declares_bearer_auth_and_pagination(fake_settings: ApiSettings) -> None:
    paths = create_app(fake_settings).openapi()["paths"]
    assert "security" not in paths["/api/v1/auth/login"]["post"]
    assert paths["/api/v1/auth/me"]["get"]["security"] == [{"HTTPBearer": []}]
    for path in ("/api/v1/workspaces", "/api/v1/workspaces/{workspace_id}/members"):
        route = paths[path]["get"]
        assert route["security"] == [{"HTTPBearer": []}]
        assert {p["name"] for p in route["parameters"] if p["in"] == "query"} == {
            "page",
            "page_size",
        }
