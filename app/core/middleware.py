"""Request IDs, access logs and unhandled errors."""

import logging
import re
import time
import uuid
from contextlib import nullcontext
from http import HTTPStatus

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import error_response
from app.core.logging import correlation_id_var, request_id_var
from app.core.metrics import HTTP_SECONDS
from app.core.tracing import request_tracer
from app.db.rls import identity

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"
# Restrict client-supplied values before including them in logs and headers.
_SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


_METHODS = frozenset({"GET", "POST", "PATCH", "PUT", "DELETE", "HEAD", "OPTIONS"})


def _accept_id(value: str | None) -> str | None:
    return value if value and _SAFE_ID.fullmatch(value) else None


class RequestContextMiddleware:
    """Use plain ASGI to preserve streaming and disconnect detection."""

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
        database_token = identity.set(None)
        correlation_token = correlation_id_var.set(correlation_id)

        started_at = time.perf_counter()
        status_code: int | None = None
        logged = False

        def log_request() -> None:
            nonlocal logged
            if logged:
                return
            logged = True
            seconds = time.perf_counter() - started_at
            # The template without the API prefix. Every ID would create a new time series.
            route = getattr(scope.get("route"), "path", "unmatched")
            method = scope["method"] if scope["method"] in _METHODS else "other"
            HTTP_SECONDS.labels(method, route, str(status_code)).observe(seconds)
            logger.info(
                "http_request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status_code": status_code,
                    "duration_ms": round(seconds * 1000, 1),
                },
            )

        async def send_with_ids(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_headers = MutableHeaders(scope=message)
                response_headers[REQUEST_ID_HEADER] = request_id
                response_headers[CORRELATION_ID_HEADER] = correlation_id
            await send(message)
            # Background tasks run after the last byte and are not a part of the request time.
            if message["type"] == "http.response.body" and not message.get("more_body"):
                log_request()

        try:
            tracer = getattr(scope["app"].state, "tracer", None)
            with request_tracer(tracer) if tracer else nullcontext():
                await self.app(scope, receive, send_with_ids)
        except Exception:
            logger.exception("unhandled_exception")
            if status_code is not None:
                # Headers are on the wire. Let the server close the connection.
                raise
            response = error_response(
                HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "Internal server error"
            )
            await response(scope, receive, send_with_ids)
        finally:
            log_request()
            request_id_var.reset(request_token)
            identity.reset(database_token)
            correlation_id_var.reset(correlation_token)
