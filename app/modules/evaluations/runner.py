"""The CLI and Celery consume the same durable plan, one checkpoint per question."""

import logging
from contextlib import AsyncExitStack, aclosing
from datetime import UTC, datetime, timedelta
from time import monotonic, perf_counter
from uuid import UUID

import httpx
from sqlalchemy import select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.evaluations.config import VERSION, Experiment, Question, revision, snapshot
from app.modules.evaluations.index import clear_index, matches, prepare
from app.modules.evaluations.meter import (
    LEASE,
    BudgetExceededError,
    LimitedProvider,
    LostLeaseError,
    Meter,
    Sessions,
)
from app.modules.evaluations.models import EvaluationResult, EvaluationRun
from app.modules.evaluations.scoring import Trace, grade, retrieval_metrics
from app.modules.search.schemas import AskRequest, SearchRequest
from app.modules.usage.budget import check_evaluation_budget
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Role
from app.providers.cache.redis import create_redis
from app.providers.embeddings.cache import MemoryEmbeddingCache
from app.providers.embeddings.providers import FakeEmbeddingProvider
from app.providers.embeddings.providers import create_provider as embedding_provider
from app.providers.limits import Throttle
from app.providers.llm.factory import create_provider, load_models, throttled
from app.providers.llm.fallback import FallbackLLMProvider
from app.rag.embeddings import EmbeddingService
from app.rag.generation import LLMService
from app.rag.pipeline import RagPipeline
from app.rag.reranking import LLMReranker
from app.rag.retrieval.service import RetrievalService
from app.rag.rewriting import LLMQueryRewriter

logger = logging.getLogger(__name__)


def validate_providers(exp: Experiment, settings: Settings) -> None:
    if exp.suite == "keyword":
        return
    provider = settings.embedding_provider
    key = settings.openai_api_key if provider == "openai" else settings.voyage_api_key
    keyword = exp.suite.startswith("keyword")
    if not keyword and provider not in ("fake", "local") and not key.get_secret_value().strip():
        raise AppError(f"Missing API key for {provider} embeddings")
    for name in (settings.llm_answer_model, settings.llm_utility_model):
        model = load_models().get(name)
        if not model:
            raise AppError("Unknown evaluation model")
        key = settings.openai_api_key if model.endpoint == "openai" else settings.minimax_api_key
        if model.endpoint not in ("fake", "local") and not key.get_secret_value().strip():
            raise AppError(f"Missing API key for {name}")
        if (not keyword and (provider == "fake") != (model.endpoint == "fake")) or (
            exp.suite == "test" and provider == "fake"
        ):
            raise AppError("Only all-offline development runs may use fake providers")


async def enqueue(
    session: AsyncSession, workspace_id: UUID, exp: Experiment, settings: Settings
) -> EvaluationRun:
    validate_providers(exp, settings)
    await check_evaluation_budget(session, workspace_id, exp.budget_usd, settings)
    run = EvaluationRun(
        workspace_id=workspace_id,
        configuration=snapshot(exp, settings),
        commit=revision(settings),
        dataset_version=VERSION,
        dispatch_after=datetime.now(UTC) + timedelta(minutes=1),
    )
    session.add(run)
    await session.commit()
    return run


async def recover_runs(session: AsyncSession, run_id: UUID | None = None) -> list[UUID]:
    now = datetime.now(UTC)
    return list(
        await session.scalars(
            update(EvaluationRun)
            .where(
                EvaluationRun.id == run_id if run_id else true(),
                EvaluationRun.status.in_(("running", "queued")),
                EvaluationRun.dispatch_after <= now,
            )
            .values(status="queued", dispatch_after=now + timedelta(minutes=1))
            .returning(EvaluationRun.id)
        )
    )


class Trial:
    def __init__(
        self,
        meter: Meter,
        settings: Settings,
        http: httpx.AsyncClient,
        keyword_only: bool,
        answer: LLMService,
        utility: LLMService,
    ):
        self.meter = meter
        self.settings = settings
        self.provider = (
            FakeEmbeddingProvider() if keyword_only else embedding_provider(settings, http)
        )
        self.meter.embedding_price = self.provider.usd_per_million
        self.answer = answer
        self.utility = utility
        self.rewriter = LLMQueryRewriter(utility, settings.llm_utility_effort)
        self.reranker = LLMReranker(utility, settings.llm_utility_effort)

    def embeddings(self) -> EmbeddingService:
        return EmbeddingService(
            self.provider,
            MemoryEmbeddingCache(),
            self.meter.record,
            concurrency=1,
            batch_tokens=self.settings.embedding_batch_tokens,
            timeout=self.settings.embedding_timeout_seconds,
        )

    async def measure(
        self, q: Question, labels: list[set[UUID]], variant: str, rep: int, search_only: bool
    ) -> EvaluationResult:
        meter = self.meter
        ctx = WorkspaceContext(meter.run.id, Role.OWNER)
        before = meter.cost
        async with meter.sessions() as session:
            retrieval = RetrievalService(
                session,
                meter.sessions,
                self.embeddings(),
                self.rewriter,
                self.reranker,
                self.settings,
            )
            if search_only:
                found = await retrieval.retrieve(ctx, SearchRequest(query=q.question))
                metrics, details = retrieval_metrics(found, labels)
                metrics["latency_ms"] = found.timings_ms.total
                query_cost = meter.cost - before
            else:
                pipeline = RagPipeline(retrieval, self.answer, self.settings, None, meter.run.id)
                trace = Trace(perf_counter())
                answer = await pipeline.ask(
                    ctx,
                    AskRequest(question=q.question),
                    emit=trace.emit,
                    trace=trace.capture,
                    regenerate=True,
                )
                query_cost = meter.cost - before
                metrics, details = retrieval_metrics(trace.found, labels)
                scores, evidence = await grade(
                    q,
                    answer,
                    trace,
                    self.utility,
                    ctx.workspace_id,
                    self.settings.llm_utility_effort,
                )
                metrics.update(scores)
                details.update(evidence)
        metrics.update(
            cost_usd=float(query_cost), judge_usd=float(meter.cost - before - query_cost)
        )
        return EvaluationResult(
            run_id=meter.run.id,
            question_id=q.id,
            variant=variant,
            repetition=rep,
            category=q.category,
            metrics=metrics,
            details=details,
        )

    async def process(self, exp: Experiment, deadline: float | None) -> str:
        meter = self.meter
        async with meter.sessions() as session:
            checkpoints = select(
                EvaluationResult.variant,
                EvaluationResult.repetition,
                EvaluationResult.question_id,
            ).where(EvaluationResult.run_id == meter.run.id)
            done = set(await session.execute(checkpoints))
        questions = exp.questions()
        for name, settings in exp.variants().items():
            remaining = [
                (rep, q)
                for rep in range(1, exp.repetitions + 1)
                for q in questions
                if (name, rep, q.id) not in done
            ]
            if not remaining:
                continue
            await prepare(meter, settings, self.embeddings())
            labels = await matches(meter, questions)
            for rep, q in remaining:
                if deadline and monotonic() >= deadline:
                    return "queued"
                item = await self.measure(
                    q, labels[q.id], name, rep, exp.suite in ("keyword", "sweep")
                )
                async with meter.sessions.begin() as session:
                    await meter.renew(session)
                    session.add(item)
        return "completed"


async def execute(
    sessions: Sessions,
    run_id: UUID,
    settings: Settings,
    *,
    seconds: int | None = None,
    resume: bool = False,
) -> str:
    async with sessions.begin() as session:
        run = await session.scalar(
            update(EvaluationRun)
            .where(
                EvaluationRun.id == run_id,
                EvaluationRun.status.in_(("queued", "failed") if resume else ("queued",)),
            )
            .values(
                status="running",
                attempt=EvaluationRun.attempt + 1,
                error=None,
                dispatch_after=datetime.now(UTC) + LEASE,
            )
            .returning(EvaluationRun)
        )
    if not run:
        return "skipped"
    error = None
    status = "failed"
    try:
        exp = Experiment.model_validate(run.configuration["experiment"])
        if snapshot(exp, settings) != run.configuration:
            raise ValueError("Evaluation inputs have changed")
        validate_providers(exp, settings)
        async with AsyncExitStack() as stack:
            redis = await stack.enter_async_context(create_redis(settings))
            meter = Meter(sessions, run, exp.budget_usd)
            throttle = Throttle(redis, "minimax", settings.minimax_rpm)
            http = await stack.enter_async_context(
                httpx.AsyncClient(
                    timeout=settings.embedding_timeout_seconds,
                    event_hooks={"request": [meter.before_embedding]},
                )
            )
            offline = exp.suite == "keyword"

            async def service(name: str) -> LLMService:
                provider = create_provider(settings, name) if not offline else None
                timeout = settings.llm_timeout_seconds
                candidates = []
                if provider:
                    # Wait for the shared rate limit before reserving money.
                    limited = LimitedProvider(provider, meter)
                    candidates = [throttled(limited, throttle, timeout, background=True)]
                llm = FallbackLLMProvider(candidates, timeout=timeout)
                await stack.enter_async_context(aclosing(llm))
                return LLMService(llm, meter.record)

            trial = Trial(
                meter,
                settings,
                http,
                exp.suite.startswith("keyword"),
                await service(settings.llm_answer_model),
                await service(settings.llm_utility_model),
            )
            status = await trial.process(exp, monotonic() + seconds if seconds else None)
    except BudgetExceededError:
        status = "budget_exhausted"
    except LostLeaseError:
        return "skipped"
    except Exception as exc:
        error = type(exc).__name__
        logger.exception("evaluation_failed", extra={"run_id": run_id})
    async with sessions.begin() as session:
        changed = await session.scalar(
            update(EvaluationRun)
            .where(
                EvaluationRun.id == run.id,
                EvaluationRun.attempt == run.attempt,
                EvaluationRun.status == "running",
            )
            .values(
                status=status, error=error, dispatch_after=datetime.now(UTC) + timedelta(minutes=1)
            )
            .returning(EvaluationRun.id)
        )
        if not changed:
            return "skipped"
        if status in ("completed", "budget_exhausted", "failed"):
            await clear_index(session, run_id)
    return status
