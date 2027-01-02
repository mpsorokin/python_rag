"""One set of errors for every model provider.

Provider messages are only inspected here. They can quote private input, so they never
reach logs, exceptions or API responses.
"""

import re
from http import HTTPStatus

from app.core.exceptions import AppError
from app.providers.recipients import NOT_ALLOWED, NOT_ALLOWED_MESSAGE


class LLMError(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "llm_unavailable"
    public_message = "Answer generation is temporarily unavailable"
    # Whether to repeat the call to the same model, and whether another model may succeed.
    retryable = False
    fallback = False

    def __init__(self, *, retry_after: float = 0) -> None:
        super().__init__(self.public_message)
        self.retry_after = retry_after


class LLMUnavailableError(LLMError):
    retryable = True
    fallback = True


class LLMRateLimitError(LLMError):
    code = "llm_rate_limited"
    retryable = True
    fallback = True


class LLMThrottledError(LLMError):
    """Our own limit for the provider account is used up. The model itself is healthy."""

    code = "llm_busy"
    public_message = "Too many model requests at the moment"
    fallback = True


class LLMTimeoutError(LLMError):
    status_code = HTTPStatus.GATEWAY_TIMEOUT
    code = "llm_timeout"
    public_message = "The model did not respond in time"
    fallback = True


class LLMAccountError(LLMError):
    """An empty balance, exhausted quota, rejected key or a model outside the plan."""

    code = "llm_account_error"
    fallback = True


class LLMRecipientError(LLMError):
    """Optional steps degrade on it like on any other LLMError."""

    status_code = HTTPStatus.CONFLICT
    code = NOT_ALLOWED
    public_message = NOT_ALLOWED_MESSAGE


class LLMRefusalError(LLMError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "llm_refused"
    public_message = "The model declined to process this request"


class LLMContextLengthError(LLMError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "llm_context_too_long"
    public_message = "The request exceeds the model's context window"


class LLMRequestError(LLMError):
    status_code = HTTPStatus.BAD_GATEWAY
    code = "llm_request_rejected"
    public_message = "The model provider rejected the request"


class LLMIncompleteError(LLMError):
    status_code = HTTPStatus.BAD_GATEWAY
    code = "llm_incomplete"
    public_message = "The model ran out of output tokens before answering"


class LLMInvalidJSONError(LLMError):
    status_code = HTTPStatus.BAD_GATEWAY
    code = "llm_invalid_json"
    public_message = "The model returned invalid structured output"


# https://platform.minimax.io/docs/api-reference/errorcode
_MINIMAX_CODES: dict[int, type[LLMError]] = {
    **dict.fromkeys((1002, 1039, 1041, 1045, 2045, 2046, 2047, 2062), LLMRateLimitError),
    **dict.fromkeys((1000, 1024, 1033, 2064), LLMUnavailableError),
    **dict.fromkeys((1001, 2066), LLMTimeoutError),
    **dict.fromkeys((1004, 1008, 2049, 2022, 2053, 2056, 2061, 2067, 2068, 2069), LLMAccountError),
    **dict.fromkeys((1026, 1027, 1046), LLMRefusalError),
}
_STATUSES: dict[int, type[LLMError]] = {
    **dict.fromkeys((401, 402, 403, 404), LLMAccountError),
    **dict.fromkeys((408, 504), LLMTimeoutError),
    429: LLMRateLimitError,
}
# Errors inside an open stream keep HTTP status 200 and carry only a type.
_STREAM_TYPES: dict[str, type[LLMError]] = {
    "rate_limit_error": LLMRateLimitError,
    "timeout_error": LLMTimeoutError,
    "authentication_error": LLMAccountError,
    "billing_error": LLMAccountError,
    "permission_error": LLMAccountError,
    "not_found_error": LLMAccountError,
    "invalid_request_error": LLMRequestError,
}
_CODE_IN_MESSAGE = re.compile(r"\((\d{4})\)\s*$")
# A model outside the M Plan is reported as invalid parameters (2013), not as 2061.
_UNKNOWN_MODEL = re.compile(r"\bunknown model\b", re.IGNORECASE)
_CONTEXT_LENGTH = re.compile(r"context[ _](?:length|window)|prompt is too long", re.IGNORECASE)


def classify_error(
    *,
    status: int | None = None,
    message: str = "",
    code: str | int | None = None,
    kind: str | None = None,
    retry_after: str | None = None,
) -> LLMError:
    """Prefer the provider's own code, because several causes share one HTTP status."""
    if match := _CODE_IN_MESSAGE.search(message):
        code = match[1]
    if code is not None and str(code).isdecimal() and int(code) in _MINIMAX_CODES:
        error = _MINIMAX_CODES[int(code)]
    elif code == "insufficient_quota" or _UNKNOWN_MODEL.search(message):
        error = LLMAccountError
    elif code == "context_length_exceeded" or _CONTEXT_LENGTH.search(message):
        error = LLMContextLengthError
    elif status is not None and status in _STATUSES:
        error = _STATUSES[status]
    elif status is not None and 400 <= status < 500:
        error = LLMRequestError
    else:
        error = _STREAM_TYPES.get(kind or "", LLMUnavailableError)
    try:
        delay = max(0.0, float(retry_after or 0))
    except ValueError:
        delay = 0
    return error(retry_after=delay)
