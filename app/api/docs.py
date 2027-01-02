"""Shared OpenAPI responses for the exception handlers and SSE endpoints."""

from typing import Any

from pydantic import BaseModel

from app.core.exceptions import AppError


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


_ERRORS = {
    400: ("bad_request", "Некорректный запрос или конфигурация"),
    401: ("unauthorized", "Неверные учётные данные или токен"),
    402: ("budget_exceeded", "Исчерпан бюджет пространства"),
    403: ("insufficient_role", "Недостаточно прав"),
    404: ("not_found", "Ресурс отсутствует или недоступен"),
    409: ("embedding_model_mismatch", "Конфликт с текущим состоянием ресурса"),
    413: ("file_too_large", "Превышен размер файла"),
    415: ("unsupported_file_type", "Неподдерживаемый тип файла"),
    422: ("validation_error", "Ошибка проверки входных данных"),
    429: ("rate_limited", "Превышен лимит запросов"),
    500: ("internal_error", "Внутренняя ошибка сервиса"),
    502: ("llm_incomplete", "Провайдер вернул некорректный ответ"),
    503: ("llm_unavailable", "Внешний сервис недоступен"),
    504: ("llm_timeout", "Истекло время ожидания модели"),
}


def errors(*statuses: int | type[AppError]) -> dict[int | str, dict[str, Any]]:
    responses: dict[int | str, dict[str, Any]] = {}
    for error in statuses:
        status = error if isinstance(error, int) else error.status_code
        code, message = _ERRORS[status]
        if not isinstance(error, int):
            code = error.code
        sample = ErrorDetail(code=code, message=message, details={}, request_id="req_abc123")
        responses[status] = {
            "description": message,
            "model": ErrorResponse,
            "content": {"application/json": {"example": {"error": sample.model_dump()}}},
        }
    return responses


STREAM: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "События SSE. После начала потока ошибки приходят как событие error.",
        "content": {
            "text/event-stream": {
                "schema": {"type": "string"},
                "example": 'event: token\ndata: {"text":"JWT"}\n\n',
            }
        },
    },
}
