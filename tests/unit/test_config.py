from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import ApiSettings, BrokerSettings, InitSettings, ProcessSettings, Settings


def test_secrets_are_hidden(fake_settings: ApiSettings) -> None:
    rendered = f"{fake_settings!r} {fake_settings} {fake_settings.database_url!r}"
    rendered += f" {fake_settings.database_url} {fake_settings.model_dump_json()}"
    assert fake_settings.jwt_secret.get_secret_value() not in rendered
    for secret in ("pg-secret-value", "redis-secret-value", "s3-access-value", "s3-secret-value"):
        assert secret not in rendered


def test_missing_required_settings_fail_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "JWT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError) as exc_info:
        ApiSettings(_env_file=None)
    missing = {error["loc"][0] for error in exc_info.value.errors()}
    assert {"postgres_user", "postgres_password", "postgres_db", "jwt_secret"} <= missing


def test_each_process_declares_only_its_own_secrets() -> None:
    def secrets(model: type[ProcessSettings]) -> set[str]:
        return {
            name for name, field in model.model_fields.items() if "Secret" in str(field.annotation)
        }

    assert secrets(BrokerSettings) == {"redis_password"}
    init = {"postgres_password", "s3_access_key", "s3_secret_key"}
    assert secrets(InitSettings) == init | {"api_db_password", "worker_db_password"}
    worker = {"redis_password", "openai_api_key", "voyage_api_key", "minimax_api_key"}
    assert secrets(Settings) == init | worker
    assert secrets(ApiSettings) - secrets(Settings) == {
        "jwt_secret",
        "metrics_token",
        "smtp_password",
    }


def test_production_requires_row_policies_and_safe_mail(fake_settings: ApiSettings) -> None:
    def load(**changes: Any) -> ApiSettings:
        values = {
            name: value.get_secret_value() if hasattr(value, "get_secret_value") else value
            for name, value in fake_settings
        }
        production = {"environment": "production", "request_rls": True, "openai_api_key": "key"}
        return ApiSettings.model_validate(values | production | changes)

    assert load().registration == "open"
    for changes, message in (
        ({"request_rls": False}, "REQUEST_RLS"),
        ({"jwt_secret": "local-dev-only-" + "x" * 32}, "JWT_SECRET"),
        ({"smtp_host": "mail.invalid"}, "SMTP_FROM"),
        (
            {"smtp_host": "mail.invalid", "smtp_from": "a@b.test", "smtp_security": "none"},
            "SMTP_SECURITY",
        ),
    ):
        with pytest.raises(ValidationError, match=message):
            load(**changes)


def test_init_requires_new_role_passwords_in_production(fake_settings: ApiSettings) -> None:
    values = {
        "environment": "production",
        "postgres_user": "owner",
        "postgres_password": "strong",
        "postgres_db": "db",
        "s3_endpoint_url": "http://s3.invalid",
        "s3_access_key": "access",
        "s3_secret_key": "secret",
        "s3_bucket": "bucket",
        "api_db_password": "strong",
    }
    with pytest.raises(ValidationError, match="WORKER_DB_PASSWORD"):
        InitSettings.model_validate(values)
