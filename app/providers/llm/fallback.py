"""Retry a struggling model, then move on to the next one."""

import asyncio
import logging
import random
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from decimal import Decimal
from time import monotonic

from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    LLMResult,
    Message,
    StreamEvent,
    TokenUsage,
)
from app.providers.llm.errors import (
    LLMAccountError,
    LLMError,
    LLMRecipientError,
    LLMThrottledError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.providers.recipients import LOCAL, allows

logger = logging.getLogger(__name__)

# With a longer Retry-After, another model answers sooner.
_MAX_RETRY_DELAY = 2.0


class _CircuitBreaker:
    """Skip a failing model for a while instead of waiting for it on every request."""

    def __init__(self, threshold: int, cooldown: float) -> None:
        self._threshold = threshold
        self._cooldown = cooldown
        self._failures = 0
        self._open_until = 0.0

    @property
    def is_open(self) -> bool:
        return monotonic() < self._open_until

    def record_failure(self, error: LLMError) -> None:
        self._failures += 1
        # Account problems do not resolve themselves between two requests.
        if self._failures >= self._threshold or isinstance(error, LLMAccountError):
            self._open_until = monotonic() + self._cooldown

    def record_success(self) -> None:
        self._failures = 0


class FallbackLLMProvider(LLMProvider):
    """Try models in order. A rejected request is not retried, as it would fail everywhere.

    Models of a company that may not receive the prompt are never called.
    """

    def __init__(
        self,
        providers: Sequence[LLMProvider],
        *,
        timeout: float = 60,
        attempts: int = 2,
        failure_threshold: int = 3,
        cooldown: float = 30,
    ) -> None:
        self._candidates = [
            (provider, _CircuitBreaker(failure_threshold, cooldown)) for provider in providers
        ]
        # Calls without a result are attributed to the first model.
        self.name = providers[0].name if providers else "none"
        self.vendor = providers[0].vendor if providers else LOCAL
        self._timeout = timeout
        self._attempts = attempts

    def cost(self, usage: TokenUsage) -> Decimal:
        return max((item.cost(usage) for item, _ in self._candidates), default=Decimal(0))

    async def generate(self, messages: Sequence[Message], options: GenerationOptions) -> LLMResult:
        return await self._run(lambda provider: provider.generate(messages, options), options)

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        async def start(
            provider: LLMProvider,
        ) -> tuple[StreamEvent, AsyncGenerator[StreamEvent, None]]:
            events = provider.stream(messages, options)
            return await anext(events), events

        # Once text has reached the caller, switching models would mix two answers.
        first, events = await self._run(start, options)
        async with aclosing(events):
            yield first
            async for event in events:
                yield event

    def permitted(self, recipients: frozenset[str] | None) -> bool:
        # Without any key the call fails later with a more useful error.
        return not self._candidates or any(
            allows(recipients, item.vendor) for item, _ in self._candidates
        )

    async def _run[T](
        self, call: Callable[[LLMProvider], Awaitable[T]], options: GenerationOptions
    ) -> T:
        # Raised as is when no model has an API key.
        error: LLMError = LLMAccountError()
        failed: list[str] = []
        candidates = [
            item for item in self._candidates if allows(options.recipients, item[0].vendor)
        ]
        if not self.permitted(options.recipients):
            raise LLMRecipientError
        for provider, breaker in candidates:
            if breaker.is_open:
                error = LLMUnavailableError()
                failed.append(provider.name)
                continue
            try:
                result = await self._attempt(provider, call)
            except LLMError as exc:
                if not exc.fallback:
                    raise
                if not isinstance(exc, LLMThrottledError):
                    breaker.record_failure(exc)
                logger.warning(
                    "llm_provider_failed", extra={"model": provider.name, "code": exc.code}
                )
                error = exc
                failed.append(provider.name)
                continue
            breaker.record_success()
            if failed:
                logger.warning(
                    "llm_fallback_used", extra={"model": provider.name, "failed_models": failed}
                )
            return result
        raise error

    async def _attempt[T](
        self, provider: LLMProvider, call: Callable[[LLMProvider], Awaitable[T]]
    ) -> T:
        attempt = 0
        while True:
            attempt += 1
            try:
                async with asyncio.timeout(self._timeout):
                    return await call(provider)
            except TimeoutError:
                raise LLMTimeoutError from None
            except LLMError as exc:
                delay = exc.retry_after
                if not exc.retryable or attempt >= self._attempts or delay > _MAX_RETRY_DELAY:
                    raise
            jitter = random.uniform(0, 0.25)  # noqa: S311 - retry jitter only
            await asyncio.sleep(max(delay, 0.25 * 2**attempt + jitter))

    async def aclose(self) -> None:
        for provider, _ in self._candidates:
            await provider.aclose()
