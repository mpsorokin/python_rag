"""Metered model calls, shared by answers and internal steps."""

import json
import re
from collections.abc import Awaitable, Callable, Sequence
from contextlib import aclosing
from time import perf_counter
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from pydantic import BaseModel, ValidationError

from app.modules.usage.models import LLMUsage
from app.modules.usage.service import UsageRecorder
from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    LLMResult,
    Message,
    StopReason,
    StreamEnd,
)
from app.providers.llm.errors import (
    LLMIncompleteError,
    LLMInvalidJSONError,
    LLMRefusalError,
    LLMUnavailableError,
)

_JSON_START = re.compile(r"[{\[]")


class LLMService:
    def __init__(self, provider: LLMProvider, record: UsageRecorder) -> None:
        self._provider = provider
        self._record = record

    async def generate(
        self,
        workspace_id: UUID,
        operation: str,
        messages: Sequence[Message],
        options: GenerationOptions,
        *,
        prompt_version: str,
        on_text: Callable[[str], Awaitable[None]] | None = None,
    ) -> LLMResult:
        """Return visible text. It may be cut short, which the stop reason tells."""
        start = perf_counter()
        if on_text is None:
            result = await self._provider.generate(messages, options)
        else:
            parts: list[str] = []
            end = None
            async with aclosing(self._provider.stream(messages, options)) as events:
                async for event in events:
                    if isinstance(event, StreamEnd):
                        end = event
                    else:
                        parts.append(event.text)
                        await on_text(event.text)
            if end is None:
                raise LLMUnavailableError
            result = LLMResult("".join(parts), end.usage, end.model, end.stop_reason, end.cost_usd)
        # Refusals and empty answers are billed too, so record them before raising.
        await self._record(
            LLMUsage(
                workspace_id=workspace_id,
                operation=operation,
                model=result.model,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                cost_usd=result.cost_usd,
                latency_ms=round((perf_counter() - start) * 1000),
                prompt_version=prompt_version,
            )
        )
        if result.stop_reason is StopReason.REFUSAL:
            raise LLMRefusalError
        if not result.text.strip():
            # Reasoning can consume the whole output limit.
            raise LLMIncompleteError
        return result

    async def generate_json[T: BaseModel](
        self,
        schema: type[T],
        workspace_id: UUID,
        operation: str,
        messages: Sequence[Message],
        options: GenerationOptions,
        *,
        prompt_version: str,
    ) -> T:
        """Ask for JSON, validate it and allow one correction.

        Callers degrade on any LLMError, including LLMInvalidJSONError.
        """
        instruction = (
            "Reply with a single JSON value and nothing else. It must match this JSON Schema:\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        conversation = [*messages, Message("system", instruction)]
        for _ in range(2):
            result = await self.generate(
                workspace_id, operation, conversation, options, prompt_version=prompt_version
            )
            try:
                return schema.model_validate(_parse_json(result.text))
            except ValidationError as exc:
                problem = "; ".join(
                    f"{'.'.join(map(str, error['loc'])) or 'value'}: {error['msg']}"
                    for error in exc.errors(include_input=False, include_url=False)
                )
            except ValueError:
                problem = "the reply is not valid JSON"
            conversation += [
                Message("assistant", result.text),
                Message("user", f"Invalid reply: {problem}. Return only the corrected JSON."),
            ]
        raise LLMInvalidJSONError


def _parse_json(text: str) -> Any:
    """Ignore code fences and remarks around the value."""
    start = _JSON_START.search(text)
    if start is None:
        raise ValueError("No JSON value")
    value, _ = json.JSONDecoder().raw_decode(text, start.start())
    return value


async def get_llm(request: Request) -> LLMService:
    service: LLMService = request.app.state.llm
    return service


LLM = Annotated[LLMService, Depends(get_llm)]
