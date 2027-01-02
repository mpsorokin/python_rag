"""Deliver one-time tokens by mail."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from http import HTTPStatus
from typing import Annotated, Protocol

from fastapi import Depends, Request

from app.core.config import ApiSettings
from app.core.exceptions import AppError

logger = logging.getLogger(__name__)
_TIMEOUT = 10


class MailUnavailableError(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "mail_unavailable"

    def __init__(self) -> None:
        super().__init__("Mail delivery is not available")


class Mailer(Protocol):
    async def send(self, to: str, subject: str, text: str) -> None: ...


class SMTPMailer(Mailer):
    def __init__(self, settings: ApiSettings) -> None:
        self._settings = settings

    async def send(self, to: str, subject: str, text: str) -> None:
        message = EmailMessage()
        message["From"], message["To"] = self._settings.smtp_from, to
        message["Subject"] = subject
        message.set_content(text)
        try:
            await asyncio.to_thread(self._send, message)
        except (OSError, smtplib.SMTPException) as exc:
            # The server's reply can quote the address.
            logger.warning("mail_failed", extra={"error_type": type(exc).__name__})
            raise MailUnavailableError from None

    def _send(self, message: EmailMessage) -> None:
        settings = self._settings
        address = (settings.smtp_host, settings.smtp_port)
        context = ssl.create_default_context()
        with (
            smtplib.SMTP_SSL(*address, timeout=_TIMEOUT, context=context)
            if settings.smtp_security == "tls"
            else smtplib.SMTP(*address, timeout=_TIMEOUT)
        ) as server:
            if settings.smtp_security == "starttls":
                server.starttls(context=context)
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password.get_secret_value())
            server.send_message(message)


def create_mailer(settings: ApiSettings) -> Mailer | None:
    return SMTPMailer(settings) if settings.smtp_host else None


async def get_mailer(request: Request) -> Mailer:
    """Without SMTP only the operator issues tokens. Never return them to the requester."""
    mailer: Mailer | None = request.app.state.mailer
    if mailer is None:
        raise MailUnavailableError
    return mailer


Mail = Annotated[Mailer, Depends(get_mailer)]
