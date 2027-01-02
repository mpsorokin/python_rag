"""Answer a question: retrieve, build the context, generate, verify."""

import logging
import re
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from time import perf_counter
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from pydantic import TypeAdapter

from app.core.config import Settings
from app.modules.auth.dependencies import CurrentUser
from app.modules.search.schemas import (
    AnswerSource,
    AnswerStatus,
    AnswerUsage,
    AskRequest,
    AskResponse,
    SearchRequest,
)
from app.modules.workspaces.dependencies import WorkspaceContext
from app.providers.cache import keys
from app.providers.cache.base import Cache, RequestCache, read_through
from app.providers.llm.base import GenerationOptions, LLMResult, Message, StopReason, TokenUsage
from app.rag.citations import TokenBuffer, check_citations, split_refusal
from app.rag.context import Context, ContextBuilder, Source
from app.rag.generation import LLM, LLMService
from app.rag.history import fit_history
from app.rag.prompts import Prompt, load_prompt
from app.rag.retrieval.service import Retrieval, RetrievalService, Retrieved

logger = logging.getLogger(__name__)

ANSWER_PROMPT = "answer-v1"
_EXCERPT_LENGTH = 300
_RESULT = TypeAdapter(LLMResult)
type Emit = Callable[[str, dict[str, object]], Awaitable[None]]


class RagPipeline:
    def __init__(
        self,
        retrieval: RetrievalService,
        llm: LLMService,
        settings: Settings,
        cache: Cache | None,
        user_id: UUID,
    ) -> None:
        self._retrieval = retrieval
        self._llm = llm
        self._cache = cache
        self._user_id = user_id
        self._model = settings.llm_answer_model
        self._prompt = load_prompt(ANSWER_PROMPT)
        self._builder = ContextBuilder(settings.token_budget, self._prompt)
        self._budget = settings.token_budget
        self._effort = settings.llm_answer_effort
        self._timings: dict[str, float] = {}

    def check_question(self, body: AskRequest) -> None:
        self._builder.check_question(body.question)

    async def ask(
        self,
        ctx: WorkspaceContext,
        body: AskRequest,
        *,
        history: Sequence[str] = (),
        emit: Emit | None = None,
        regenerate: bool = False,
        trace: Callable[[Retrieved, Context, LLMResult | None], None] | None = None,
    ) -> AskResponse:
        start = perf_counter()
        self.check_question(body)
        memory = fit_history(history, self._budget.history)
        prompt, builder = self._prompt, self._builder
        if memory:
            instructions = load_prompt("history-v1")
            prompt = Prompt(
                ANSWER_PROMPT + "+" + instructions.version,
                self._prompt.text + "\n" + instructions.text,
            )
            builder = ContextBuilder(self._budget, prompt)
        if emit:
            await emit("retrieval_started", {})
        with self._stage("retrieval"):
            search = SearchRequest(query=body.question, filters=body.filters)
            retrieved = await self._retrieval.retrieve_with_settings(ctx, search, memory)
            found, settings = retrieved.response, retrieved.settings
        with self._stage("context"):
            context = builder.build(found.items, settings.context_top_k, history)

        if emit:
            await emit("sources", {"count": len(context.sources)})
        buffer = TokenBuffer({s.source_id for s in context.sources})
        sent: list[str] = []

        async def token(delta: str) -> None:
            if emit and (text := buffer.feed(delta)):
                sent.append(text)
                await emit("token", {"text": text})

        result: LLMResult | None = None
        answer, status, cited = "", AnswerStatus.INSUFFICIENT_CONTEXT, []
        details: dict[str, object] = {}
        if context.sources:
            with self._stage("generation"):
                result = await self._generate(
                    ctx,
                    body,
                    builder.messages(body.question, context),
                    prompt.version,
                    retrieved,
                    memory,
                    token if emit else None,
                    regenerate,
                )
            with self._stage("verification"):
                refused, text = split_refusal(result.text)
                checked = check_citations(text, {item.source_id for item in context.sources})
                details = {
                    "model": result.model,
                    "citations": checked.total,
                    "invalid_citations": checked.invalid,
                    "invalid_citation_ratio": round(checked.invalid_ratio, 3),
                }
                if refused:
                    # The text only explains what is missing, so its citations prove nothing.
                    answer = check_citations(text, ()).text
                elif checked.cited or not settings.citations_required:
                    complete = result.stop_reason is StopReason.END
                    status = AnswerStatus.ANSWERED if complete else AnswerStatus.INCOMPLETE
                    answer = checked.text
                    cited = [item for item in context.sources if item.source_id in checked.cited]
                else:
                    details["unverified_answer"] = True

        answer = answer or _refusal(body.question)
        # Cache hits and local refusals have no provider deltas. Flush any held suffix too.
        if emit and answer.startswith(prefix := "".join(sent)) and len(answer) > len(prefix):
            await emit("token", {"text": answer[len(prefix) :]})
        latency_ms = round((perf_counter() - start) * 1000)
        if trace:
            trace(retrieved, context, result)
        logger.info(
            "rag_completed",
            extra={
                "workspace_id": ctx.workspace_id,
                "status": status,
                "prompt_version": prompt.version,
                "search_mode": found.search_mode,
                "degraded": found.degraded,
                "retrieved": len(found.items),
                "context_sources": len(context.sources),
                "context_tokens": context.tokens,
                "timings_ms": self._timings,
                "retrieval_timings_ms": {
                    name: round(value, 1) for name, value in found.timings_ms.model_dump().items()
                },
                "latency_ms": latency_ms,
                **details,
            },
        )
        return AskResponse(
            answer=answer,
            status=status,
            sources=[_to_response(item) for item in cited],
            degraded=found.degraded,
            usage=AnswerUsage(
                input_tokens=result.usage.input_tokens if result else 0,
                output_tokens=result.usage.output_tokens if result else 0,
            ),
            latency_ms=latency_ms,
        )

    async def _generate(
        self,
        ctx: WorkspaceContext,
        body: AskRequest,
        messages: list[Message],
        prompt_version: str,
        retrieved: Retrieved,
        memory: str,
        on_text: Callable[[str], Awaitable[None]] | None,
        bypass: bool,
    ) -> LLMResult:
        options = GenerationOptions(
            effort=self._effort,
            answer_tokens=self._budget.answer,
            reasoning_tokens=self._budget.reasoning,
            temperature=retrieved.settings.temperature,
        )
        generated = False

        async def generate() -> LLMResult:
            nonlocal generated
            generated = True
            return await self._llm.generate(
                ctx.workspace_id,
                "answer",
                messages,
                options,
                prompt_version=prompt_version,
                on_text=on_text,
            )

        if bypass or retrieved.response.degraded:
            return await generate()
        key = keys.answer(
            ctx.workspace_id,
            retrieved.index_version,
            self._model,
            prompt_version,
            {
                "user": str(self._user_id),
                "embedding": retrieved.response.embedding_model,
                "settings": retrieved.settings.model_dump(mode="json"),
                "filters": body.filters.model_dump(mode="json"),
                "generation": asdict(options),
                "prompt": messages[-1].content,
                "chunks": [str(item.chunk_id) for item in retrieved.response.items],
            },
            body.question,
            memory,
        )

        def ttl(value: LLMResult) -> int:
            if value.stop_reason is not StopReason.END or value.model != self._model:
                return 0
            return keys.ANSWER_TTL

        result = await read_through(self._cache, key, ttl, _RESULT, generate)
        return result if generated else replace(result, usage=TokenUsage())

    @contextmanager
    def _stage(self, name: str) -> Iterator[None]:
        start = perf_counter()
        try:
            yield
        finally:
            self._timings[name] = round((perf_counter() - start) * 1000, 1)


def _refusal(question: str) -> str:
    """No model is involved here, so the language is guessed from the script."""
    if re.search(r"[а-яё]", question, re.IGNORECASE):
        return "В документах недостаточно информации для ответа на этот вопрос."
    return "The documents do not contain enough information to answer this question."


def _to_response(source: Source) -> AnswerSource:
    hit = source.hit
    excerpt = hit.content
    if len(excerpt) > _EXCERPT_LENGTH:
        excerpt = excerpt[:_EXCERPT_LENGTH].rsplit(maxsplit=1)[0] + "…"
    return AnswerSource(
        source_id=source.source_id,
        document_id=hit.document_id,
        filename=hit.filename,
        section=hit.section_title,
        page=hit.page_number,
        chunk_id=hit.chunk_id,
        excerpt=excerpt,
    )


async def get_pipeline(
    request: Request, retrieval: Retrieval, llm: LLM, cache: RequestCache, user: CurrentUser
) -> RagPipeline:
    return RagPipeline(retrieval, llm, request.app.state.settings, cache, user.id)


Pipeline = Annotated[RagPipeline, Depends(get_pipeline)]
