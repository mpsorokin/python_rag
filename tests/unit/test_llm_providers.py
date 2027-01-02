import json
import logging
from collections.abc import AsyncGenerator, Sequence
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx2
import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.providers.llm import fallback
from app.providers.llm.adapters import AnthropicCompatibleProvider, OpenAICompatibleProvider
from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    Message,
    StopReason,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TokenUsage,
)
from app.providers.llm.errors import (
    LLMAccountError,
    LLMContextLengthError,
    LLMError,
    LLMIncompleteError,
    LLMInvalidJSONError,
    LLMRateLimitError,
    LLMRefusalError,
    LLMRequestError,
    LLMThrottledError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.providers.llm.factory import create_llm, create_provider, create_utility_llm, load_models
from app.providers.llm.fallback import FallbackLLMProvider
from app.providers.recipients import LOCAL
from app.rag.generation import LLMService
from benchmarks.llm_models import selected_models

MESSAGES = [Message("system", "Be brief"), Message("user", "private question")]
OPTIONS = GenerationOptions(effort="low", answer_tokens=300, reasoning_tokens=200, temperature=0.1)


def sse(*events: dict[str, Any]) -> httpx2.Response:
    lines = [
        f"event: {event.get('type', 'message')}\ndata: {json.dumps(event)}\n\n" for event in events
    ]
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, content="".join(lines).encode()
    )


def anthropic_stream(stop_reason: str = "end_turn", text: str = "ok") -> httpx2.Response:
    return sse(
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "hidden"},
        },
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text}},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason},
            "usage": {"input_tokens": 76, "output_tokens": 11, "cache_read_input_tokens": 128},
        },
        {"type": "message_stop"},
    )


def openai_stream(finish_reason: str = "stop") -> httpx2.Response:
    def chunk(**values: Any) -> dict[str, Any]:
        return {"id": "1", "created": 1, "model": "m", "object": "chat.completion.chunk", **values}

    return sse(
        chunk(choices=[{"index": 0, "delta": {"reasoning_content": "hidden"}}]),
        chunk(choices=[{"index": 0, "delta": {"content": "ok"}}]),
        chunk(choices=[{"index": 0, "delta": {}, "finish_reason": finish_reason}]),
        chunk(
            choices=[],
            usage={
                "prompt_tokens": 204,
                "completion_tokens": 11,
                "total_tokens": 215,
                "prompt_tokens_details": {"cached_tokens": 128},
            },
            base_resp={"status_code": 0, "status_msg": ""},
        ),
    )


type Adapter = type[AnthropicCompatibleProvider] | type[OpenAICompatibleProvider]


def connect(
    adapter: Adapter, model: str, response: httpx2.Response | Exception
) -> tuple[LLMProvider, list[dict[str, Any]]]:
    bodies: list[dict[str, Any]] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        if isinstance(response, Exception):
            raise response
        return response

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
    provider = adapter(
        load_models()[model], SecretStr("key"), "http://llm.test/v1", timeout=5, http_client=client
    )
    return provider, bodies


async def test_both_formats_give_equal_usage_and_hide_reasoning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    model = "MiniMax-M4"
    anthropic, _ = connect(AnthropicCompatibleProvider, model, anthropic_stream())
    openai, _ = connect(OpenAICompatibleProvider, model, openai_stream())
    first = await anthropic.generate(MESSAGES, OPTIONS)
    assert first == await openai.generate(MESSAGES, OPTIONS)
    assert first.text == "ok" and first.stop_reason is StopReason.END
    assert first.usage == TokenUsage(input_tokens=204, output_tokens=11, cached_tokens=128)
    # 76 new tokens at 0.80, 128 cached at 0.05 and 11 output at 3.10 per million.
    assert first.cost_usd == Decimal("0.0001013")
    assert "hidden" not in caplog.text and "private question" not in caplog.text


async def test_unsupported_parameters_are_not_sent(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app")
    provider, bodies = connect(AnthropicCompatibleProvider, "MiniMax-M4", anthropic_stream())
    await provider.generate(MESSAGES, OPTIONS)
    sent = bodies[0]
    assert "temperature" not in sent and "thinking" not in sent
    assert sent["output_config"] == {"effort": "low"}
    assert sent["max_tokens"] == 500
    assert sent["system"] == "Be brief"
    assert [record.__dict__["parameter"] for record in caplog.records] == ["temperature"]

    direct = GenerationOptions(
        effort="none", answer_tokens=300, reasoning_tokens=200, temperature=0.1
    )
    provider, bodies = connect(AnthropicCompatibleProvider, "DeepSeek-Flash", anthropic_stream())
    await provider.generate(MESSAGES, direct)
    assert bodies[0]["temperature"] == 0.1 and bodies[0]["thinking"] == {"type": "disabled"}
    assert bodies[0]["max_tokens"] == 300 and "output_config" not in bodies[0]

    provider, bodies = connect(OpenAICompatibleProvider, "MiniMax-M3.1-Flash", openai_stream())
    await provider.generate(MESSAGES, direct)
    # This model always reasons, so the lowest level and the reserve are used instead.
    assert bodies[0]["reasoning_effort"] == "low" and bodies[0]["max_completion_tokens"] == 500
    assert "temperature" not in bodies[0] and "response_format" not in bodies[0]


def failure(status: int, message: str, **error: Any) -> httpx2.Response:
    body = {"type": "error", "error": {"type": "x", "message": message, **error}}
    return httpx2.Response(status, json=body)


@pytest.mark.parametrize("adapter", [AnthropicCompatibleProvider, OpenAICompatibleProvider])
@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (failure(429, "rate limit (1002)"), LLMRateLimitError),
        (failure(429, "usage limit exceeded (2056)"), LLMAccountError),
        (failure(500, "insufficient balance (1008)"), LLMAccountError),
        (failure(401, "login fail"), LLMAccountError),
        (failure(500, "high load (2064)"), LLMUnavailableError),
        (failure(529, "overloaded"), LLMUnavailableError),
        (failure(400, "invalid params, unknown model 'x' (2013)"), LLMAccountError),
        (failure(400, "unknown parameter (2013)"), LLMRequestError),
        (failure(400, "context window exceeds limit (2013)"), LLMContextLengthError),
        (failure(400, "input content flagged (1026)"), LLMRefusalError),
        # A failure reported with HTTP 200, as a plain body and inside a stream.
        (httpx2.Response(200, json={"base_resp": {"status_code": 1008}}), LLMAccountError),
        (httpx2.Response(200, json={"unexpected": True}), LLMUnavailableError),
        (sse(), LLMUnavailableError),
        (httpx2.ReadTimeout("slow"), LLMTimeoutError),
        (httpx2.ConnectError("down"), LLMUnavailableError),
    ],
)
async def test_errors_are_unified(
    adapter: Adapter, response: httpx2.Response | Exception, expected: type[LLMError]
) -> None:
    provider, _ = connect(adapter, "MiniMax-M4", response)
    with pytest.raises(LLMError) as caught:
        await provider.generate(MESSAGES, OPTIONS)
    assert type(caught.value) is expected
    assert str(caught.value) == expected.public_message


async def test_errors_inside_a_stream() -> None:
    overloaded = {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
    provider, _ = connect(AnthropicCompatibleProvider, "MiniMax-M4", sse(overloaded))
    with pytest.raises(LLMUnavailableError):
        await provider.generate(MESSAGES, OPTIONS)
    chunk = {"id": "1", "choices": [], "base_resp": {"status_code": 1039, "status_msg": "TPM"}}
    provider, _ = connect(OpenAICompatibleProvider, "MiniMax-M4", sse(chunk))
    with pytest.raises(LLMRateLimitError):
        await provider.generate(MESSAGES, OPTIONS)


class ScriptedProvider(LLMProvider):
    """Raise or answer according to the script. The last step repeats."""

    vendor: str = LOCAL

    def __init__(self, name: str, *script: LLMError | str) -> None:
        self.name = name
        self.calls: list[Sequence[Message]] = []
        self._script = script

    async def stream(
        self, messages: Sequence[Message], options: GenerationOptions
    ) -> AsyncGenerator[StreamEvent, None]:
        step = self._script[min(len(self.calls), len(self._script) - 1)]
        self.calls.append(list(messages))
        if isinstance(step, LLMError):
            raise step
        yield TextDelta(step)
        yield StreamEnd(TokenUsage(5, 2), self.name, StopReason.END, Decimal(1))


@pytest.fixture(autouse=True)
def sleep(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock()
    monkeypatch.setattr("asyncio.sleep", mock)
    return mock


@pytest.mark.parametrize(
    ("error", "calls"),
    [
        (LLMUnavailableError(), 2),
        (LLMRateLimitError(), 2),
        (LLMRateLimitError(retry_after=30), 1),
        (LLMTimeoutError(), 1),
        (LLMAccountError(), 1),
    ],
)
async def test_fallback_when_the_primary_fails(
    error: LLMError, calls: int, caplog: pytest.LogCaptureFixture
) -> None:
    primary, backup = ScriptedProvider("primary", error), ScriptedProvider("backup", "answer")
    provider = FallbackLLMProvider([primary, backup])
    result = await provider.generate(MESSAGES, OPTIONS)
    assert (result.text, result.model) == ("answer", "backup")
    assert len(primary.calls) == calls
    used = next(record for record in caplog.records if record.message == "llm_fallback_used")
    assert used.__dict__["model"] == "backup" and used.__dict__["failed_models"] == ["primary"]


async def test_no_fallback_for_a_rejected_request() -> None:
    for error in (LLMRequestError(), LLMRefusalError(), LLMContextLengthError()):
        primary, backup = ScriptedProvider("primary", error), ScriptedProvider("backup", "answer")
        with pytest.raises(type(error)):
            await FallbackLLMProvider([primary, backup]).generate(MESSAGES, OPTIONS)
        assert len(primary.calls) == 1 and not backup.calls
    with pytest.raises(LLMAccountError):
        await FallbackLLMProvider([]).generate(MESSAGES, OPTIONS)


async def test_circuit_opens_and_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr(fallback, "monotonic", lambda: now)
    primary = ScriptedProvider("primary", *[LLMUnavailableError()] * 2, "recovered")
    backup = ScriptedProvider("backup", "answer")
    provider = FallbackLLMProvider([primary, backup], attempts=1, failure_threshold=2, cooldown=30)
    for _ in range(4):
        assert (await provider.generate(MESSAGES, OPTIONS)).text == "answer"
    assert len(primary.calls) == 2
    now += 30
    assert (await provider.generate(MESSAGES, OPTIONS)).text == "recovered"


async def test_own_rate_limit_does_not_open_the_circuit() -> None:
    """The model works. Waiting for our own limit must not switch it off for everyone."""
    primary = ScriptedProvider("primary", *[LLMThrottledError(retry_after=4)] * 5, "answer")
    provider = FallbackLLMProvider([primary], failure_threshold=2)
    for _ in range(5):
        with pytest.raises(LLMThrottledError) as error:
            await provider.generate(MESSAGES, OPTIONS)
        assert error.value.retry_after == 4
    assert (await provider.generate(MESSAGES, OPTIONS)).text == "answer"
    backup = ScriptedProvider("backup", "other")
    busy = ScriptedProvider("busy", LLMThrottledError())
    assert (await FallbackLLMProvider([busy, backup]).generate(MESSAGES, OPTIONS)).text == "other"


def test_reservation_covers_the_highest_possible_cost(fake_settings: Settings) -> None:
    settings = fake_settings.model_copy(
        update={
            "minimax_api_key": SecretStr("key"),
            "openai_api_key": SecretStr("key"),
            "llm_answer_model": "MiniMax-M3.1-Flash",
            "llm_fallback_models": "gpt-6-luna",
        }
    )
    provider = create_llm(settings)
    assert provider.name == "MiniMax-M3.1-Flash"
    models = load_models()
    text = [Message("user", "Сколько стоит? 🧾" * 50)]
    bound = provider.max_cost(text, OPTIONS)
    # Three bytes of Cyrillic text or more per token in practice, and one in the worst case.
    worst = TokenUsage(len(text[0].content.encode()), 1)
    for name in ("MiniMax-M3.1-Flash", "gpt-6-luna"):
        assert bound > models[name].usd_per_million.cost(worst)


async def test_stream_switches_models_only_before_the_first_token() -> None:
    primary = ScriptedProvider("primary", LLMAccountError())
    provider = FallbackLLMProvider([primary, ScriptedProvider("backup", "answer")])
    events = [event async for event in provider.stream(MESSAGES, OPTIONS)]
    assert events[0] == TextDelta("answer") and isinstance(events[1], StreamEnd)

    class Interrupted(ScriptedProvider):
        async def stream(
            self, messages: Sequence[Message], options: GenerationOptions
        ) -> AsyncGenerator[StreamEvent, None]:
            yield TextDelta("partial")
            raise LLMUnavailableError

    backup = ScriptedProvider("backup", "answer")
    provider = FallbackLLMProvider([Interrupted("primary", ""), backup])
    with pytest.raises(LLMUnavailableError):
        [event async for event in provider.stream(MESSAGES, OPTIONS)]
    assert not backup.calls


async def test_empty_and_refused_answers_are_billed() -> None:
    for reason, text, expected in (
        ("max_tokens", "", LLMIncompleteError),
        ("refusal", "no", LLMRefusalError),
    ):
        provider, _ = connect(
            AnthropicCompatibleProvider, "MiniMax-M4", anthropic_stream(reason, text)
        )
        record = AsyncMock()
        with pytest.raises(expected):
            await LLMService(provider, record).generate(
                uuid4(), "answer", MESSAGES, OPTIONS, prompt_version="v1"
            )
        assert record.await_args is not None and record.await_args.args[0].output_tokens == 11


class Ranking(BaseModel):
    ids: list[int]


async def test_generate_json_corrects_once_then_gives_up() -> None:
    async def ask(*script: str) -> tuple[Ranking, ScriptedProvider]:
        provider = ScriptedProvider("model", *script)
        service = LLMService(provider, AsyncMock())
        result = await service.generate_json(
            Ranking, uuid4(), "rerank", MESSAGES, OPTIONS, prompt_version="v1"
        )
        return result, provider

    result, provider = await ask('Here it is:\n```json\n{"ids": [2, 1]}\n```')
    assert result.ids == [2, 1] and len(provider.calls) == 1
    result, provider = await ask('{"ids": "x"}', '{"ids": [3]}')
    assert result.ids == [3]
    assert provider.calls[1][-2].content == '{"ids": "x"}'
    assert "ids: Input should be a valid list" in provider.calls[1][-1].content
    with pytest.raises(LLMInvalidJSONError):
        await ask("not json")


async def test_default_llm_is_flash_even_with_an_embedding_key(fake_settings: Settings) -> None:
    settings = fake_settings.model_copy(
        update={"minimax_api_key": SecretStr("key"), "openai_api_key": SecretStr("embedding")}
    )
    for chain in (create_llm(settings), create_utility_llm(settings, 5)):
        try:
            assert [item.name for item, _ in chain._candidates] == ["MiniMax-M3.1-Flash"]
        finally:
            await chain.aclose()
    assert selected_models([], settings) == [("MiniMax-M3.1-Flash", "medium")]
    assert settings.llm_utility_effort == "medium"


def test_models_without_a_key_are_skipped(fake_settings: Settings) -> None:
    settings = fake_settings.model_copy(
        update={"minimax_api_key": SecretStr("key"), "llm_fallback_models": "gpt-6-luna"}
    )
    assert create_provider(settings, "gpt-6-luna") is None
    chain = create_llm(settings)
    assert [item.name for item, _ in chain._candidates] == ["MiniMax-M3.1-Flash"]
    production = fake_settings.model_copy(update={"environment": "production"})
    with pytest.raises(ValueError, match="requires an API key"):
        create_llm(production)
    with pytest.raises(ValueError, match="for testing only"):
        create_provider(production, "fake")
    with pytest.raises(ValueError, match="Unknown LLM model"):
        create_provider(settings, "missing")
