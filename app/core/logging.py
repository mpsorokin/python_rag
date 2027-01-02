"""Structured JSON logging with request and correlation IDs."""

import json
import logging
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)

# Fields missing from an empty record come from the caller's extra argument.
_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}
# Uvicorn duplicates the message with ANSI color codes.
_IGNORED_ATTRS = _STANDARD_ATTRS | {"color_message"}
# At DEBUG these libraries log request bodies with questions, passages and credentials.
# At INFO they add a line for every call, which the application already records.
_VERBOSE_LOGGERS = (
    "aiobotocore",
    "anthropic",
    "asyncio",
    "boto3",
    "botocore",
    "httpcore",
    "httpcore2",
    "httpx",
    "httpx2",
    "kombu",
    "openai",
    "python_multipart",
    "sqlalchemy",
    "urllib3",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "request_id": request_id_var.get(),
            "correlation_id": correlation_id_var.get(),
        }
        for key, value in vars(record).items():
            if key not in _IGNORED_ATTRS:
                payload.setdefault(key, value)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)

    def formatException(self, ei: Any) -> str:  # noqa: N802 - overrides logging.Formatter
        """Keep types and stack frames only. Messages can quote documents, queries and keys."""
        lines: list[str] = []
        exc: BaseException | None = ei[1]
        seen: set[int] = set()
        while exc is not None and id(exc) not in seen:
            seen.add(id(exc))
            lines += traceback.format_tb(exc.__traceback__)
            lines.append(f"{type(exc).__module__}.{type(exc).__qualname__}\n")
            exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
        return "".join(lines)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in _VERBOSE_LOGGERS:
        logging.getLogger(name).setLevel(max(logging.WARNING, root.level))

    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    # RequestContextMiddleware already logs the request ID and duration.
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.handlers = []
    access_logger.propagate = False
