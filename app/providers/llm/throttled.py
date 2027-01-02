"""Wait for a slot in the shared rate limit before every call, including retries."""

from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from decimal import Decimal

from app.providers.limits import NoCapacityError, Throttle
from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    Message,
    StreamEvent,
    TokenUsage,
)
from app.providers.llm.errors import LLMThrottledError


class ThrottledLLMProvider(LLMProvider):
    def __init__(
        self, provider: LLMProvider, throttle: Throttle, *, background: bool, max_wait: float
    ) -> None:
        self._provider = provider
        self._throttle = throttle
        self._background = background
        self._max_wait = max_wait
        self.name = provider.name
        self.vendor = provider.vendor

    def cost(self, usage: TokenUsage) -> Decimal:
        return self._provider.cost(usage)

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        try:
            await self._throttle.acquire(background=self._background, max_wait=self._max_wait)
        except NoCapacityError as exc:
            raise LLMThrottledError(retry_after=exc.retry_after) from None
        async with aclosing(self._provider.stream(messages, options)) as events:
            async for event in events:
                yield event

    async def aclose(self) -> None:
        await self._provider.aclose()
