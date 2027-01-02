"""Adapters over the official SDKs. Both work with any compatible base URL."""

import json
import logging
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import anthropic
import httpx2
import openai
from anthropic.types import MessageParam, OutputConfigParam, ThinkingConfigParam
from openai.types.chat import ChatCompletionMessageParam
from pydantic import SecretStr

from app.core.config import Effort
from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    Message,
    ModelCapabilities,
    StopReason,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TokenUsage,
)
from app.providers.llm.errors import LLMError, LLMTimeoutError, LLMUnavailableError, classify_error

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Parameters:
    max_tokens: int
    thinking: bool
    effort: Effort | None
    temperature: float | None


class ModelAdapter(LLMProvider):
    def __init__(self, model: ModelCapabilities) -> None:
        self.model = model
        self.name = model.name
        self.vendor = model.vendor
        self._reported: set[str] = set()

    def cost(self, usage: TokenUsage) -> Decimal:
        return self.model.usd_per_million.cost(usage)

    def _parameters(self, options: GenerationOptions) -> _Parameters:
        """Drop what the model does not support instead of failing the request."""
        model = self.model
        effort = options.effort
        if effort == "none" and not model.can_disable_thinking:
            self._report_ignored("effort=none")
            effort = "low"
        thinking = effort != "none"
        if thinking and not model.supports_effort:
            self._report_ignored("effort")
        # Models that accept a temperature only do so with reasoning turned off.
        temperature = options.temperature
        if temperature is not None and (thinking or not model.supports_temperature):
            self._report_ignored("temperature")
            temperature = None
        reserve = options.reasoning_tokens if thinking else 0
        return _Parameters(
            max_tokens=min(options.answer_tokens + reserve, model.max_output_tokens),
            thinking=thinking,
            effort=effort if model.supports_effort else None,
            temperature=temperature,
        )

    def _report_ignored(self, parameter: str) -> None:
        # The set of ignored parameters is fixed per model, so one record is enough.
        if parameter not in self._reported:
            self._reported.add(parameter)
            logger.info("llm_parameter_ignored", extra={"model": self.name, "parameter": parameter})

    def _end(self, usage: TokenUsage | None, stop_reason: StopReason) -> StreamEnd:
        if usage is None:
            logger.warning("llm_usage_missing", extra={"model": self.name})
            usage = TokenUsage()
        return StreamEnd(usage, self.name, stop_reason, self.cost(usage))


def _split_system(messages: Sequence[Message]) -> tuple[str, list[Message]]:
    system = "\n\n".join(item.content for item in messages if item.role == "system")
    return system, [item for item in messages if item.role != "system"]


def _check_base_resp(payload: Mapping[str, Any] | None) -> None:
    """MiniMax adds its own status to the body, whatever the HTTP status says."""
    status = (payload or {}).get("base_resp")
    if isinstance(status, Mapping) and status.get("status_code"):
        raise classify_error(
            code=status["status_code"], message=str(status.get("status_msg") or "")
        )


async def _check_stream(response: httpx2.Response) -> None:
    """A JSON body in place of an event stream can only be a failure."""
    if "json" not in response.headers.get("content-type", ""):
        return
    try:
        payload = json.loads(await response.aread())
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        _check_base_resp(payload)
    raise LLMUnavailableError


def _error_details(body: object) -> Mapping[str, Any]:
    """OpenAI unwraps the nested error object, Anthropic does not."""
    if isinstance(body, Mapping):
        nested = body.get("error")
        return nested if isinstance(nested, Mapping) else body
    return {}


def _translate(exc: anthropic.APIError | openai.APIError) -> LLMError:
    if isinstance(exc, anthropic.APITimeoutError | openai.APITimeoutError):
        return LLMTimeoutError()
    details = _error_details(exc.body)
    status: int | None = None
    retry_after: str | None = None
    if isinstance(exc, anthropic.APIStatusError | openai.APIStatusError):
        status = exc.status_code
        retry_after = exc.response.headers.get("retry-after")
    return classify_error(
        status=status,
        message=str(details.get("message") or ""),
        code=details.get("code"),
        kind=details.get("type"),
        retry_after=retry_after,
    )


class AnthropicCompatibleProvider(ModelAdapter):
    def __init__(
        self,
        model: ModelCapabilities,
        api_key: SecretStr,
        base_url: str,
        *,
        timeout: float,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        super().__init__(model)
        # Retries belong to FallbackLLMProvider, which knows what is worth repeating.
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key.get_secret_value(),
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
            http_client=http_client,
        )

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        parameters = self._parameters(options)
        system, turns = _split_system(messages)
        conversation: list[MessageParam] = []
        for item in turns:
            if item.role == "assistant":
                conversation.append({"role": "assistant", "content": item.content})
            else:
                conversation.append({"role": "user", "content": item.content})
        thinking: ThinkingConfigParam | anthropic.Omit = anthropic.omit
        if self.model.can_disable_thinking:
            thinking = {"type": "adaptive"} if parameters.thinking else {"type": "disabled"}
        output: OutputConfigParam | anthropic.Omit = anthropic.omit
        if parameters.effort is not None and parameters.effort != "none":
            output = {"effort": parameters.effort}
        # The SDK dropped this argument, but other models behind the same API accept it.
        extra_body = (
            None if parameters.temperature is None else {"temperature": parameters.temperature}
        )
        usage: TokenUsage | None = None
        stop_reason: StopReason | None = None
        try:
            async with await self._client.messages.create(
                model=self.name,
                max_tokens=parameters.max_tokens,
                system=system or anthropic.omit,
                messages=conversation,
                thinking=thinking,
                output_config=output,
                extra_body=extra_body,
                stream=True,
            ) as events:
                await _check_stream(events.response)
                async for event in events:
                    _check_base_resp(event.model_extra)
                    if event.type == "content_block_delta" and event.delta.type == "text_delta":
                        yield TextDelta(event.delta.text)
                    elif event.type == "message_delta":
                        # Counters are cumulative, so the last event holds the totals.
                        # Here input_tokens excludes everything served from the cache.
                        cached = event.usage.cache_read_input_tokens or 0
                        written = event.usage.cache_creation_input_tokens or 0
                        usage = TokenUsage(
                            input_tokens=(event.usage.input_tokens or 0) + cached + written,
                            output_tokens=event.usage.output_tokens,
                            cached_tokens=cached,
                            cache_write_tokens=written,
                        )
                        match event.delta.stop_reason:
                            case "max_tokens" | "model_context_window_exceeded":
                                stop_reason = StopReason.MAX_TOKENS
                            case "refusal":
                                stop_reason = StopReason.REFUSAL
                            case str():
                                stop_reason = StopReason.END
        except anthropic.APIError as exc:
            raise _translate(exc) from None
        if stop_reason is None:
            raise LLMUnavailableError
        yield self._end(usage, stop_reason)

    async def aclose(self) -> None:
        await self._client.close()


class OpenAICompatibleProvider(ModelAdapter):
    def __init__(
        self,
        model: ModelCapabilities,
        api_key: SecretStr,
        base_url: str,
        *,
        timeout: float,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        super().__init__(model)
        self._client = openai.AsyncOpenAI(
            api_key=api_key.get_secret_value(),
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
            http_client=http_client,
        )

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        parameters = self._parameters(options)
        system, turns = _split_system(messages)
        conversation: list[ChatCompletionMessageParam] = []
        if system:
            conversation.append({"role": "system", "content": system})
        for item in turns:
            if item.role == "assistant":
                conversation.append({"role": "assistant", "content": item.content})
            else:
                conversation.append({"role": "user", "content": item.content})
        # Models without depth control still accept "none" to turn reasoning off.
        effort = parameters.effort if parameters.thinking else "none"
        usage: TokenUsage | None = None
        stop_reason: StopReason | None = None
        try:
            async with await self._client.chat.completions.create(
                model=self.name,
                max_completion_tokens=parameters.max_tokens,
                messages=conversation,
                reasoning_effort=openai.omit if effort is None else effort,
                temperature=(
                    openai.omit if parameters.temperature is None else parameters.temperature
                ),
                response_format=(
                    {"type": "json_object"}
                    if options.json_object and self.model.supports_json_object
                    else openai.omit
                ),
                stream=True,
                stream_options={"include_usage": True},
            ) as chunks:
                await _check_stream(chunks.response)
                async for chunk in chunks:
                    _check_base_resp(chunk.model_extra)
                    if chunk.usage is not None:
                        # Here prompt_tokens already includes everything served from the cache.
                        details = chunk.usage.prompt_tokens_details
                        usage = TokenUsage(
                            input_tokens=chunk.usage.prompt_tokens,
                            output_tokens=chunk.usage.completion_tokens,
                            cached_tokens=(details and details.cached_tokens) or 0,
                            cache_write_tokens=(details and details.cache_write_tokens) or 0,
                        )
                    for choice in chunk.choices:
                        if choice.delta.content:
                            yield TextDelta(choice.delta.content)
                        match choice.finish_reason:
                            case "length":
                                stop_reason = StopReason.MAX_TOKENS
                            case "content_filter":
                                stop_reason = StopReason.REFUSAL
                            case str():
                                stop_reason = StopReason.END
        except openai.APIError as exc:
            raise _translate(exc) from None
        if stop_reason is None:
            raise LLMUnavailableError
        yield self._end(usage, stop_reason)

    async def aclose(self) -> None:
        await self._client.close()
