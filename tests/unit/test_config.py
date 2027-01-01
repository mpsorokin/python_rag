import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_secrets_are_hidden(fake_settings: Settings) -> None:
    rendered = f"{fake_settings!r} {fake_settings} {fake_settings.database_url!r}"
    rendered += f" {fake_settings.database_url} {fake_settings.model_dump_json()}"
    assert fake_settings.jwt_secret.get_secret_value() not in rendered
    for secret in ("pg-secret-value", "redis-secret-value", "s3-access-value", "s3-secret-value"):
        assert secret not in rendered


def test_missing_required_settings_fail_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "JWT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)
    missing = {error["loc"][0] for error in exc_info.value.errors()}
    assert {"postgres_user", "postgres_password", "postgres_db", "jwt_secret"} <= missing
