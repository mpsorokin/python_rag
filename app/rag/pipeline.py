"""Answer a question: retrieve, build the context, generate, verify."""

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import Session
from app.modules.search.schemas import (
    AnswerSource,
    AnswerStatus,
    AnswerUsage,
    AskRequest,
    AskResponse,
    SearchRequest,
)
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.repository import get_workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.providers.llm.base import GenerationOptions, LLMResult, StopReason
from app.rag.citations import check_citations, split_refusal
from app.rag.context import Context, ContextBuilder, Source
from app.rag.embeddings import Embeddings, EmbeddingService
from app.rag.generation import LLM, LLMService
from app.rag.prompts import load_prompt
from app.rag.retrieval.vector import VectorRetriever

logger = logging.getLogger(__name__)

ANSWER_PROMPT = "answer-v1"
_EXCERPT_LENGTH = 300


class RagPipeline:
    def __init__(
        self,
        session: AsyncSession,
        embeddings: EmbeddingService,
        llm: LLMService,
        settings: Settings,
    ) -> None:
        self._session = session
        self._retriever = VectorRetriever(session, embeddings)
        self._llm = llm
        self._prompt = load_prompt(ANSWER_PROMPT)
        self._builder = ContextBuilder(settings.token_budget, self._prompt)
        self._budget = settings.token_budget
        self._effort = settings.llm_answer_effort
        self._timings: dict[str, float] = {}

    async def ask(self, ctx: WorkspaceContext, body: AskRequest) -> AskResponse:
        start = perf_counter()
        self._builder.check_question(body.question)
        workspace = await get_workspace(self._session, ctx)
        settings = WorkspaceSettings.model_validate(workspace.settings)

        with self._stage("retrieval"):
            search = SearchRequest(query=body.question, filters=body.filters)
            hits = (await self._retriever.retrieve(ctx, search)).items
            # Return the connection to the pool before the slow model call.
            await self._session.commit()
        with self._stage("context"):
            context = self._builder.build(hits, settings.context_top_k)

        result: LLMResult | None = None
        answer, status, cited = "", AnswerStatus.INSUFFICIENT_CONTEXT, []
        details: dict[str, object] = {}
        if context.sources:
            with self._stage("generation"):
                result = await self._generate(ctx, body.question, context, settings)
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

        latency_ms = round((perf_counter() - start) * 1000)
        logger.info(
            "rag_completed",
            extra={
                "workspace_id": ctx.workspace_id,
                "status": status,
                "prompt_version": self._prompt.version,
                "retrieved": len(hits),
                "context_sources": len(context.sources),
                "context_tokens": context.tokens,
                "timings_ms": self._timings,
                "latency_ms": latency_ms,
                **details,
            },
        )
        return AskResponse(
            answer=answer or _refusal(body.question),
            status=status,
            sources=[_to_response(item) for item in cited],
            usage=AnswerUsage(
                input_tokens=result.usage.input_tokens if result else 0,
                output_tokens=result.usage.output_tokens if result else 0,
            ),
            latency_ms=latency_ms,
        )

    async def _generate(
        self, ctx: WorkspaceContext, question: str, context: Context, settings: WorkspaceSettings
    ) -> LLMResult:
        return await self._llm.generate(
            ctx.workspace_id,
            "answer",
            self._builder.messages(question, context),
            GenerationOptions(
                effort=self._effort,
                answer_tokens=self._budget.answer,
                reasoning_tokens=self._budget.reasoning,
                temperature=settings.temperature,
            ),
            prompt_version=self._prompt.version,
        )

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
    request: Request, session: Session, embeddings: Embeddings, llm: LLM
) -> RagPipeline:
    return RagPipeline(session, embeddings, llm, request.app.state.settings)


Pipeline = Annotated[RagPipeline, Depends(get_pipeline)]
