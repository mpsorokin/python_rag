"""Идентификаторы запроса, лог запроса и ответ на необработанные ошибки."""

import logging
import re
import time
import uuid
from http import HTTPStatus

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import error_response
from app.core.logging import correlation_id_var, request_id_var

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"
# Чужое значение попадает в логи и заголовки, поэтому формат ограничен.
_SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _accept_id(value: str | None) -> str | None:
    return value if value and _SAFE_ID.fullmatch(value) else None


class RequestContextMiddleware:
    """Чистый ASGI: BaseHTTPMiddleware мешает streaming и отслеживанию разрыва соединения."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id = _accept_id(headers.get(REQUEST_ID_HEADER)) or f"req_{uuid.uuid4().hex}"
        correlation_id = _accept_id(headers.get(CORRELATION_ID_HEADER)) or request_id
        request_token = request_id_var.set(request_id)
        correlation_token = correlation_id_var.set(correlation_id)

        started_at = time.perf_counter()
        status_code: int | None = None

        async def send_with_ids(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_headers = MutableHeaders(scope=message)
                response_headers[REQUEST_ID_HEADER] = request_id
                response_headers[CORRELATION_ID_HEADER] = correlation_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_ids)
        except Exception:
            logger.exception("unhandled_exception")
            if status_code is not None:
                # Ответ уже начат, изменить статус нельзя: пусть сервер оборвёт соединение.
                raise
            response = error_response(
                HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "Внутренняя ошибка сервера"
            )
            await response(scope, receive, send_with_ids)
        finally:
            logger.info(
                "http_request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status_code": status_code,
                    "duration_ms": round((time.perf_counter() - started_at) * 1000, 1),
                },
            )
            request_id_var.reset(request_token)
            correlation_id_var.reset(correlation_token)
