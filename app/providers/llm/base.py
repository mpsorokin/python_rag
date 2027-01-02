"""Provider-independent messages, results and the LLM contract."""

from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Effort
from app.providers.llm.errors import LLMUnavailableError
from app.providers.recipients import LOCAL, allows


class StopReason(StrEnum):
    END = "end"
    MAX_TOKENS = "max_tokens"
    REFUSAL = "refusal"


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class GenerationOptions:
    """Effort has no default: models fall back to the slowest level when it is omitted."""

    effort: Effort
    answer_tokens: int
    # Added to the answer limit, because providers count reasoning against the same maximum.
    reasoning_tokens: int = 0
    temperature: float | None = None
    json_object: bool = False
    # Companies allowed to receive this prompt. None lifts the restriction.
    recipients: frozenset[str] | None = None


@dataclass(frozen=True)
class TokenUsage:
    """Input includes cached tokens for every provider. Output includes reasoning."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class LLMResult:
    text: str
    usage: TokenUsage
    model: str
    stop_reason: StopReason
    cost_usd: Decimal


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class StreamEnd:
    usage: TokenUsage
    model: str
    stop_reason: StopReason
    cost_usd: Decimal


type StreamEvent = TextDelta | StreamEnd


class Prices(BaseModel):
    """USD per million tokens."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input: Decimal = Field(ge=0)
    output: Decimal = Field(ge=0)
    cache_read: Decimal = Field(ge=0)
    cache_write: Decimal | None = Field(default=None, ge=0)

    def cost(self, usage: TokenUsage) -> Decimal:
        write = self.input if self.cache_write is None else self.cache_write
        uncached = usage.input_tokens - usage.cached_tokens - usage.cache_write_tokens
        return (
            uncached * self.input
            + usage.cached_tokens * self.cache_read
            + usage.cache_write_tokens * write
            + usage.output_tokens * self.output
        ) / 1_000_000


class ModelCapabilities(BaseModel):
    """What one model supports on one endpoint."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    endpoint: Literal["minimax-anthropic", "minimax-openai", "openai", "fake", "local"]
    supports_temperature: bool
    supports_effort: bool
    can_disable_thinking: bool
    supports_json_object: bool
    context_window: int = Field(ge=1)
    max_output_tokens: int = Field(ge=1)
    usd_per_million: Prices

    @property
    def vendor(self) -> str:
        """Who receives the prompt. Every model on the MiniMax platform counts as MiniMax."""
        return LOCAL if self.endpoint == "fake" else self.endpoint.split("-")[0]


class LLMProvider(Protocol):
    name: str
    # No default: a provider that does not say where the text goes must fail, not pass.
    vendor: str

    def permitted(self, recipients: frozenset[str] | None) -> bool:
        return allows(recipients, self.vendor)

    def cost(self, usage: TokenUsage) -> Decimal:
        """List price of a call. With several candidate models, the highest one."""
        return Decimal(0)

    def max_output_tokens(self, options: GenerationOptions) -> int:
        return options.answer_tokens + options.reasoning_tokens

    def max_cost(self, messages: Sequence[Message], options: GenerationOptions) -> Decimal:
        """Upper bound for a reservation. A token is never shorter than one UTF-8 byte."""
        framing = 256 + 32 * len(messages)
        size = framing + sum(len(item.content.encode()) for item in messages)
        return self.cost(TokenUsage(size, self.max_output_tokens(options)))

    def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        """Yield visible text, then exactly one StreamEnd. Reasoning is never yielded."""
        ...

    async def generate(self, messages: Sequence[Message], options: GenerationOptions) -> LLMResult:
        text: list[str] = []
        end: StreamEnd | None = None
        async for event in self.stream(messages, options):
            if isinstance(event, StreamEnd):
                end = event
            else:
                text.append(event.text)
        if end is None:
            raise LLMUnavailableError
        return LLMResult("".join(text), end.usage, end.model, end.stop_reason, end.cost_usd)

    async def aclose(self) -> None:
        return None
