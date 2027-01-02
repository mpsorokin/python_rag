"""Application factory for uvicorn app.main:create_app --factory."""

import secrets
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from functools import partial
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api import health, metrics
from app.api.docs import errors
from app.api.limits import IpLimit
from app.core.config import ApiSettings, get_api_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.security import hash_password
from app.core.tracing import exporter
from app.db import rls
from app.db.session import create_engine, create_session_factory
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.conversations.router import router as conversation_router
from app.modules.documents.router import router as document_router
from app.modules.evaluations.router import router as evaluation_router
from app.modules.invitations.router import router as invitation_router
from app.modules.search.router import router as search_router
from app.modules.usage.budget import Budget
from app.modules.usage.router import router as usage_router
from app.modules.usage.service import usage_recorder
from app.modules.workspaces.recipients import recipient_policy
from app.modules.workspaces.router import router as workspace_router
from app.providers.cache.redis import RedisCache, create_redis
from app.providers.limits import RequestLimiter, Throttle
from app.providers.llm.factory import create_budget_llm, create_llm, create_utility_llm
from app.providers.llm.fallback import FallbackLLMProvider
from app.providers.mail import create_mailer
from app.providers.storage.s3 import S3FileStorage, create_s3_client
from app.rag.embeddings import create_embeddings
from app.rag.generation import LLMService
from app.rag.reranking import LLMReranker
from app.rag.rewriting import LLMQueryRewriter
from app.workers.broker import EVALUATE, OCR, create_celery, send_job


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create clients without requiring external services to be reachable at startup."""
    settings: ApiSettings = app.state.settings
    app.state.dummy_password_hash = await hash_password(secrets.token_urlsafe(32))
    engine = create_engine(settings)
    if settings.request_rls:
        rls.install(engine)
    app.state.session_factory = create_session_factory(engine)
    redis = create_redis(settings)
    broker = create_celery(settings)
    throttle = Throttle(redis, "minimax", settings.minimax_rpm)
    economy = create_budget_llm(settings, throttle)
    app.state.limiter = RequestLimiter(redis)
    app.state.mailer = create_mailer(settings)
    policy = recipient_policy(app.state.session_factory)

    def utility(timeout: float, *, background: bool = False) -> aclosing[FallbackLLMProvider]:
        return aclosing(create_utility_llm(settings, timeout, throttle, background=background))

    try:
        async with (
            AsyncExitStack() as optional,
            exporter(settings.otlp_traces_endpoint) as tracer,
            create_s3_client(settings) as s3,
            httpx.AsyncClient(timeout=settings.embedding_timeout_seconds) as client,
            aclosing(create_llm(settings, throttle)) as llm,
            utility(settings.llm_timeout_seconds, background=True) as summary,
            utility(settings.rewrite_timeout_seconds) as rewriting,
            utility(settings.rerank_timeout_seconds) as reranking,
        ):
            app.state.storage = S3FileStorage(s3, settings.s3_bucket)
            app.state.tracer = tracer
            app.state.cache = RedisCache(
                redis,
                lock_seconds=6 * settings.embedding_timeout_seconds
                + settings.rewrite_timeout_seconds
                + settings.rerank_timeout_seconds
                + 10,
            )
            app.state.embeddings = create_embeddings(
                settings, client, app.state.session_factory, query_cache=app.state.cache
            )
            app.state.dispatch = partial(send_job, broker)
            app.state.dispatch_ocr = partial(send_job, broker, task=OCR)
            app.state.dispatch_evaluation = partial(send_job, broker, task=EVALUATE)

            record = usage_recorder(app.state.session_factory, settings)
            budget = Budget(app.state.session_factory, settings)
            effort = settings.llm_utility_effort
            app.state.llm = LLMService(llm, record, budget, economy, policy)
            app.state.complex_llm = None
            if settings.llm_complex_model:
                complex_settings = settings.model_copy(
                    update={
                        "llm_answer_model": settings.llm_complex_model,
                        "llm_fallback_models": "",
                    }
                )
                routed = await optional.enter_async_context(
                    aclosing(create_llm(complex_settings, throttle))
                )
                app.state.complex_llm = LLMService(routed, record, budget, economy, policy)
            app.state.summarizer = LLMService(summary, record, budget, policy=policy)
            app.state.rewriter = LLMQueryRewriter(
                LLMService(rewriting, record, budget, policy=policy), effort
            )
            app.state.reranker = LLMReranker(
                LLMService(reranking, record, budget, policy=policy), effort
            )

            async def check_postgres() -> None:
                async with engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))

            async def check_redis() -> None:
                await redis.ping()

            async def check_s3() -> None:
                await s3.head_bucket(Bucket=settings.s3_bucket)

            app.state.readiness_probe = health.ReadinessProbe(
                {"postgres": check_postgres, "redis": check_redis, "s3": check_s3},
                timeout_seconds=settings.readiness_timeout_seconds,
            )
            yield
    finally:
        broker.close()
        if economy:
            await economy.aclose()
        await redis.aclose()
        await engine.dispose()


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    settings = settings or get_api_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="KnowledgeHub AI",
        version="0.1.0",
        lifespan=lifespan,
        # A JSON body is read into memory before validation. Uploads have a limit of their own.
        max_body_size=1024 * 1024,
    )
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(metrics.router)
    app.mount("/search-lab", StaticFiles(directory=Path(__file__).parent / "lab", html=True))
    for router in (
        auth_router,
        workspace_router,
        invitation_router,
        audit_router,
        document_router,
        conversation_router,
        search_router,
        evaluation_router,
        usage_router,
    ):
        common = (422, 429, 500) if router is auth_router else (401, 422, 429, 500)
        app.include_router(
            router, prefix="/api/v1", dependencies=[IpLimit], responses=errors(*common)
        )
    return app
