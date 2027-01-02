"""Application errors and a common error response."""

import math
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.logging import request_id_var


class AppError(Exception):
    """Base error with a message safe to display to the client."""

    status_code: int = HTTPStatus.BAD_REQUEST
    code: str = "bad_request"
    # Seconds until a retry makes sense. Sent as Retry-After if positive.
    retry_after: float = 0

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error = {
        "code": code,
        "message": message,
        "details": jsonable_encoder(details),
        "request_id": request_id_var.get(),
    }
    return JSONResponse({"error": error}, status_code=status_code, headers=headers)


async def _handle_app_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - guaranteed by add_exception_handler
    headers = {"Retry-After": str(math.ceil(exc.retry_after))} if exc.retry_after > 0 else None
    return error_response(exc.status_code, exc.code, exc.message, exc.details, headers)


async def _handle_http_exception(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)  # noqa: S101
    code = HTTPStatus(exc.status_code).name.lower()
    headers = dict(exc.headers) if exc.headers else None
    return error_response(exc.status_code, code, str(exc.detail), headers=headers)


async def _handle_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Omit input and ctx because they can contain passwords.
    details = [{"loc": e["loc"], "message": e["msg"], "type": e["type"]} for e in exc.errors()]
    return error_response(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "validation_error",
        "Request validation failed",
        details,
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(HTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
