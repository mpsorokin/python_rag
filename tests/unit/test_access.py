"""Recipients of data, mail delivery and the environment of each container."""

import logging
import smtplib
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
import yaml  # type: ignore[import-untyped]

from app.core.config import ApiSettings
from app.modules.workspaces.models import Role
from app.modules.workspaces.recipients import configured_recipients
from app.providers.llm.base import GenerationOptions, Message
from app.providers.llm.errors import LLMRecipientError
from app.providers.llm.factory import load_models
from app.providers.llm.throttled import ThrottledLLMProvider
from app.providers.mail import MailUnavailableError, SMTPMailer, create_mailer
from app.providers.recipients import LOCAL, Recipient, allows
from app.rag.generation import LLMService
from tests.integration.helpers import SpyLLM

MESSAGES = [Message("user", "private")]


def test_every_model_belongs_to_a_known_company() -> None:
    vendors = {name: model.vendor for name, model in load_models().items()}
    assert vendors.pop("fake") == LOCAL
    assert vendors.pop("Qwen3-4B-Instruct-2507-Q4_K_M") == LOCAL
    assert set(vendors.values()) <= set(Recipient)
    assert allows(frozenset(), LOCAL) and allows(None, "openai")
    assert not allows(frozenset({"minimax"}), "openai")


def test_new_workspaces_do_not_allow_the_fallback(fake_settings: ApiSettings) -> None:
    settings = fake_settings.model_copy(
        update={"embedding_provider": "voyage", "llm_fallback_models": "gpt-6-luna"}
    )
    assert configured_recipients(settings) == [Recipient.MINIMAX, Recipient.VOYAGE]
    settings = settings.model_copy(update={"llm_budget_model": "gpt-6-luna"})
    assert Recipient.OPENAI in configured_recipients(settings)


async def test_provider_without_permission_gets_nothing() -> None:
    spy = SpyLLM()
    spy.vendor = "openai"
    policy = AsyncMock(return_value=frozenset({"minimax"}))
    service = LLMService(spy, AsyncMock(), policy=policy)
    with pytest.raises(LLMRecipientError):
        await service.generate(
            uuid4(), "summary", MESSAGES, GenerationOptions("low", 10), prompt_version="v1"
        )
    assert not spy.sent
    # A wrapper must not hide the company behind it.
    assert ThrottledLLMProvider(spy, MagicMock(), background=False, max_wait=1).vendor == "openai"


def test_local_models_need_no_external_recipients(fake_settings: ApiSettings) -> None:
    name = "Qwen3-4B-Instruct-2507-Q4_K_M"
    settings = fake_settings.model_copy(
        update={
            "embedding_provider": "local",
            "llm_answer_model": name,
            "llm_utility_model": name,
            "llm_complex_model": "",
            "llm_budget_model": "",
        }
    )
    assert configured_recipients(settings) == []


def test_only_owners_grant_ownership() -> None:
    assert Role.OWNER.can_grant(Role.OWNER) and Role.ADMIN.can_grant(Role.ADMIN)
    assert not Role.ADMIN.can_grant(Role.OWNER)
    assert not Role.MEMBER.can_grant(Role.VIEWER)


async def test_mail_requires_tls_and_hides_server_errors(
    fake_settings: ApiSettings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert create_mailer(fake_settings) is None
    settings = fake_settings.model_copy(
        update={"smtp_host": "mail.invalid", "smtp_from": "kb@example.com", "smtp_user": "user"}
    )
    server = MagicMock()
    smtp = MagicMock()
    smtp.return_value.__enter__.return_value = server
    monkeypatch.setattr(smtplib, "SMTP", smtp)
    mailer = SMTPMailer(settings)
    await mailer.send("reader@example.com", "Subject", "one-time-token")
    assert [call[0] for call in server.method_calls] == ["starttls", "login", "send_message"]
    assert server.send_message.call_args.args[0]["To"] == "reader@example.com"

    server.starttls.side_effect = smtplib.SMTPNotSupportedError("reader@example.com")
    server.reset_mock()
    with caplog.at_level(logging.WARNING), pytest.raises(MailUnavailableError):
        await mailer.send("reader@example.com", "Subject", "one-time-token")
    server.send_message.assert_not_called()
    assert "reader@example.com" not in caplog.text and "one-time-token" not in caplog.text


@pytest.mark.parametrize("name", ["docker-compose.yml", "docker-compose.prod.yml"])
def test_containers_get_only_the_credentials_they_use(name: str) -> None:
    with open(name, encoding="utf-8") as file:  # noqa: PTH123
        services: dict[str, Any] = yaml.safe_load(file)["services"]
    environments = {key: services[key]["environment"] for key in ("init", "worker", "ocr", "beat")}
    environments["api"] = services["api"]["environment"]

    def holders(variable: str) -> set[str]:
        return {key for key, environment in environments.items() if variable in environment}

    assert holders("JWT_SECRET") == holders("SMTP_PASSWORD") == {"api"}
    assert holders("MINIMAX_API_KEY") == {"api", "worker"}
    assert holders("POSTGRES_PASSWORD") == holders("S3_SECRET_KEY") == set(environments) - {"beat"}
    # Without the address the key would go to the default host.
    assert holders("OPENAI_API_KEY") == holders("OPENAI_BASE_URL") == {"api", "worker", "ocr"}
    assert holders("API_DB_PASSWORD") == holders("WORKER_DB_PASSWORD") == {"init"}
    users = {key: item.get("POSTGRES_USER") for key, item in environments.items()}
    assert users["api"] == "knowledgehub_api"
    assert users["worker"] == users["ocr"] == "knowledgehub_worker"
    assert environments["api"]["REQUEST_RLS"] == "true"


def test_development_settings_do_not_open_production() -> None:
    # .env.example sets REGISTRATION=open, and operators can pass it to the production stack.
    with open("docker-compose.prod.yml", encoding="utf-8") as file:  # noqa: PTH123
        api = yaml.safe_load(file)["services"]["api"]["environment"]
    assert api["REGISTRATION"] == "${PROD_REGISTRATION:-invitation}"
