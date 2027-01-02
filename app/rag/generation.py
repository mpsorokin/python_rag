"""Metered model calls, shared by answers and internal steps."""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import replace
from time import perf_counter
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from pydantic import BaseModel, ValidationError

from app.modules.usage.budget import Budget
from app.modules.usage.models import LLMUsage
from app.modules.usage.service import UsageRecorder
from app.providers.llm.base import (
    GenerationOptions,
    LLMProvider,
    LLMResult,
    Message,
    StopReason,
    StreamEnd,
    TokenUsage,
)
from app.providers.llm.errors import (
    LLMIncompleteError,
    LLMInvalidJSONError,
    LLMRecipientError,
    LLMRefusalError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.providers.recipients import RecipientPolicy
from app.rag.tokens import estimate_tokens

logger = logging.getLogger(__name__)

_JSON_START = re.compile(r"[{\[]")


class LLMService:
    def __init__(
        self,
        provider: LLMProvider,
        record: UsageRecorder,
        budget: Budget | None = None,
        economy: LLMProvider | None = None,
        policy: RecipientPolicy | None = None,
    ) -> None:
        """The economy model answers for workspaces that prefer it to a refusal.

        The policy names the companies that may receive the text of a workspace. Only calls
        without workspace data, such as evaluation, do without it.
        """
        self._provider = provider
        self._record = record
        self._budget = budget
        self._economy = economy
        self._policy = policy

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

        if self._policy is not None:
            options = replace(options, recipients=await self._policy(workspace_id))
            if not self._provider.permitted(options.recipients):
                raise LLMRecipientError

        async def call(provider: LLMProvider) -> LLMResult:
            return await self._call(
                provider, workspace_id, operation, messages, options, prompt_version, on_text
            )

        if self._budget is None:
            return await call(self._provider)
        amount = self._provider.max_cost(messages, options)
        # Do not reserve the price of a model that may not receive the text.
        economy = self._economy
        if economy and not economy.permitted(options.recipients):
            economy = None
        economy_amount = economy.max_cost(messages, options) if economy else None
        async with self._budget.hold(workspace_id, amount, economy_amount) as hold:
            return await call(economy if hold.economy and economy else self._provider)

    async def _call(
        self,
        provider: LLMProvider,
        workspace_id: UUID,
        operation: str,
        messages: Sequence[Message],
        options: GenerationOptions,
        prompt_version: str,
        on_text: Callable[[str], Awaitable[None]] | None,
    ) -> LLMResult:
        start = perf_counter()
        parts: list[str] = []
        try:
            if on_text is None:
                result = await provider.generate(messages, options)
            else:
                end = None
                async with aclosing(provider.stream(messages, options)) as events:
                    async for event in events:
                        if isinstance(event, StreamEnd):
                            end = event
                        else:
                            parts.append(event.text)
                            await on_text(event.text)
                if end is None:
                    raise LLMUnavailableError
                text = "".join(parts)
                result = LLMResult(text, end.usage, end.model, end.stop_reason, end.cost_usd)
        except BaseException as exc:
            # The provider bills a call that we abandon. Otherwise disconnecting before the end
            # of every answer would bypass the spending limits.
            if parts or isinstance(exc, asyncio.CancelledError | LLMTimeoutError):
                tokens = TokenUsage(
                    sum(estimate_tokens(item.content) for item in messages),
                    estimate_tokens("".join(parts)),
                )
                usage = LLMUsage(
                    workspace_id=workspace_id,
                    operation=operation,
                    model=provider.name,
                    input_tokens=tokens.input_tokens,
                    output_tokens=tokens.output_tokens,
                    cost_usd=provider.cost(tokens),
                    latency_ms=round((perf_counter() - start) * 1000),
                    prompt_version=prompt_version,
                    estimated=True,
                )
                await asyncio.shield(self._record_interrupted(usage))
            raise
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

    async def _record_interrupted(self, usage: LLMUsage) -> None:
        try:
            await self._record(usage)
        except Exception:
            # Do not replace the original error or swallow a cancellation.
            logger.exception("usage_not_recorded")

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
