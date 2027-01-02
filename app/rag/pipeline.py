"""Answer a question: retrieve, build the context, generate, verify."""

import asyncio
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
from app.core.exceptions import AppError
from app.core.metrics import RAG_REQUESTS, RAG_STAGE_SECONDS, RAG_TTFT_SECONDS
from app.core.tracing import span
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
from app.rag import semantic
from app.rag.citations import TokenBuffer, check_citations, split_refusal
from app.rag.context import Context, ContextBuilder, Source
from app.rag.generation import LLM, LLMService
from app.rag.history import fit_history
from app.rag.prompts import Prompt, load_prompt
from app.rag.retrieval.coverage import focus
from app.rag.retrieval.service import Retrieval, RetrievalService, Retrieved
from app.rag.strategy import complex_question

logger = logging.getLogger(__name__)

ANSWER_PROMPT = "answer-v2"
ANSWER_PROMPT_RU = "answer-v2-cyrillic-evidence"
SINGLE_DOCUMENT_PROMPT_RU = "answer-v2-excerpts"
_CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)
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
        complex_llm: LLMService | None = None,
    ) -> None:
        self._retrieval = retrieval
        self._llm = llm
        self._cache = cache
        self._user_id = user_id
        self._model = settings.llm_answer_model
        self._complex_llm = complex_llm
        self._complex_model = settings.llm_complex_model
        self._prompt = load_prompt(ANSWER_PROMPT)
        self._builder = ContextBuilder(settings.token_budget, self._prompt)
        self._budget = settings.token_budget
        self._effort = settings.llm_answer_effort
        self._timings: dict[str, float] = {}
        # Fields of the final log record. Never add text of questions, passages or answers.
        self._event: dict[str, object] = {}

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
        self._timings, self._event = {}, {}
        start = perf_counter()
        status, code = "success", None
        try:
            with span("ask"):
                return await self._ask(ctx, body, start, history, emit, regenerate, trace)
        except (asyncio.CancelledError, ConnectionAbortedError):
            status = "cancelled"
            raise
        except Exception as exc:
            status = "error"
            code = exc.code if isinstance(exc, AppError) else "internal_error"
            raise
        finally:
            self._finish(ctx, status, code, perf_counter() - start)

    def _finish(self, ctx: WorkspaceContext, status: str, code: str | None, seconds: float) -> None:
        RAG_REQUESTS.labels(status).inc()
        for stage, duration in self._timings.items():
            # Zero marks a stage that did not run, for example after a cache hit.
            if duration:
                RAG_STAGE_SECONDS.labels(stage).observe(duration)
        logger.info(
            "rag_pipeline_completed",
            extra={
                "workspace_id": ctx.workspace_id,
                "status": status,
                "error_code": code,
                **{f"{stage}_ms": _ms(duration) for stage, duration in self._timings.items()},
                "total_ms": _ms(seconds),
                **self._event,
            },
        )

    async def _ask(
        self,
        ctx: WorkspaceContext,
        body: AskRequest,
        start: float,
        history: Sequence[str],
        emit: Emit | None,
        regenerate: bool,
        trace: Callable[[Retrieved, Context, LLMResult | None], None] | None,
    ) -> AskResponse:
        self.check_question(body)
        memory = fit_history(history, self._budget.history)
        prompt = self._prompt
        if _CYRILLIC.search(body.question):
            single = len(body.filters.document_ids or ()) == 1
            prompt = load_prompt(SINGLE_DOCUMENT_PROMPT_RU if single else ANSWER_PROMPT_RU)
        if memory:
            instructions = load_prompt("history-v1")
            prompt = Prompt(
                prompt.version + "+" + instructions.version,
                prompt.text + "\n" + instructions.text,
            )
        builder = self._builder if prompt is self._prompt else ContextBuilder(self._budget, prompt)
        self._event["prompt_version"] = prompt.version
        if emit:
            await emit("retrieval_started", {})
        search = SearchRequest(query=body.question, filters=body.filters)
        retrieved = await self._retrieval.retrieve_with_settings(ctx, search, memory)
        found, settings = retrieved.response, retrieved.settings
        # Here "retrieval" is the database search alone, without the calls to providers.
        stages = found.timings_ms.model_dump(exclude={"total"})
        self._timings |= {stage: duration / 1000 for stage, duration in stages.items()}
        with self._stage("context"):
            hits = found.items
            if found.search_mode == "hybrid" and not memory and not settings.graph_retrieval:
                hits = focus(body.question, hits)
            context = builder.build(hits, settings.context_top_k, history)
        self._event |= {
            "search_mode": found.search_mode,
            "degraded": found.degraded,
            "retrieved_chunks": len(found.items),
            "selected_chunks": len(context.sources),
            "context_tokens": context.tokens,
            "input_tokens": 0,
            "output_tokens": 0,
        }

        if emit:
            await emit("sources", {"count": len(context.sources)})
        buffer = TokenBuffer({s.source_id for s in context.sources})
        sent: list[str] = []

        async def send(emit: Emit, text: str) -> None:
            if not sent:
                ttft = perf_counter() - start
                RAG_TTFT_SECONDS.observe(ttft)
                self._event["ttft_ms"] = _ms(ttft)
            sent.append(text)
            await emit("token", {"text": text})

        async def token(delta: str) -> None:
            if emit and (text := buffer.feed(delta)):
                await send(emit, text)

        result: LLMResult | None = None
        answer, status, cited = "", AnswerStatus.INSUFFICIENT_CONTEXT, []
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
                self._event |= {
                    "model": result.model,
                    "input_tokens": result.usage.input_tokens,
                    "output_tokens": result.usage.output_tokens,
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
                    self._event["unverified_answer"] = True

        answer = answer or _refusal(body.question)
        # Cache hits and local refusals have no provider deltas. Flush any held suffix too.
        if emit and answer.startswith(prefix := "".join(sent)) and len(answer) > len(prefix):
            await send(emit, answer[len(prefix) :])
        latency_ms = round((perf_counter() - start) * 1000)
        if trace:
            trace(retrieved, context, result)
        self._event["answer_status"] = status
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
        llm, model = self._llm, self._model
        if self._complex_llm and complex_question(body.question):
            llm, model = self._complex_llm, self._complex_model

        async def generate() -> LLMResult:
            nonlocal generated
            generated = True
            return await llm.generate(
                ctx.workspace_id,
                "answer",
                messages,
                options,
                prompt_version=prompt_version,
                on_text=on_text,
            )

        if bypass or retrieved.response.degraded:
            return await generate()
        scope = {
            "user": str(self._user_id),
            "embedding": retrieved.response.embedding_model,
            "settings": retrieved.settings.model_dump(mode="json"),
            "filters": body.filters.model_dump(mode="json"),
            "generation": asdict(options),
            "context": messages[-1].content.rsplit("<question>", 1)[0],
            "chunks": [str(item.chunk_id) for item in retrieved.response.items],
        }

        def cache_key(question: str) -> str:
            return keys.answer(
                ctx.workspace_id,
                retrieved.index_version,
                model,
                prompt_version,
                scope,
                question,
                memory,
            )

        def ttl(value: LLMResult) -> int:
            if value.stop_reason is not StopReason.END or value.model != model:
                return 0
            return keys.ANSWER_TTL

        async def reuse_or_generate() -> LLMResult:
            found = retrieved.response
            if (
                not self._cache
                or not retrieved.settings.semantic_cache_enabled
                or memory
                or found.search_mode == "keyword"
                or found.rewritten_query
            ):
                return await generate()
            alias = "semantic:" + cache_key(semantic.intent(body.question))
            vector, cached = await semantic.lookup(
                self._cache, alias, ctx.workspace_id, found.embedding_model, body.question
            )
            if cached and ttl(cached):
                self._event["semantic_hit"] = True
                return cached
            value = await generate()
            if vector and ttl(value):
                entry = semantic.Candidate(vector=vector, result=value)
                await self._cache.set(alias, entry.model_dump_json().encode(), keys.ANSWER_TTL)
            return value

        result = await read_through(
            self._cache, cache_key(body.question), ttl, _RESULT, reuse_or_generate
        )
        self._event["answer_cached"] = not generated
        return result if generated else replace(result, usage=TokenUsage())

    @contextmanager
    def _stage(self, name: str) -> Iterator[None]:
        start = perf_counter()
        try:
            with span(name):
                yield
        finally:
            self._timings[name] = perf_counter() - start


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def _refusal(question: str) -> str:
    """No model is involved here, so the language is guessed from the script."""
    if _CYRILLIC.search(question):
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
    state = request.app.state
    return RagPipeline(retrieval, llm, state.settings, cache, user.id, state.complex_llm)


Pipeline = Annotated[RagPipeline, Depends(get_pipeline)]
