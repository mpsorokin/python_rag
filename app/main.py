"""Application factory for uvicorn app.main:create_app --factory."""

import secrets
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from functools import partial

import httpx
from fastapi import FastAPI
from sqlalchemy import text

from app.api import health
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.security import hash_password
from app.db.session import create_engine, create_session_factory
from app.modules.auth.router import router as auth_router
from app.modules.conversations.router import router as conversation_router
from app.modules.documents.router import router as document_router
from app.modules.evaluations.router import router as evaluation_router
from app.modules.search.router import router as search_router
from app.modules.usage.service import usage_recorder
from app.modules.workspaces.router import router as workspace_router
from app.providers.cache.redis import RedisCache, create_redis
from app.providers.llm.factory import create_llm, create_utility_llm
from app.providers.storage.s3 import S3FileStorage, create_s3_client
from app.rag.embeddings import create_embeddings
from app.rag.generation import LLMService
from app.rag.reranking import LLMReranker
from app.rag.rewriting import LLMQueryRewriter
from app.workers.broker import EVALUATE, create_celery, send_job


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create clients without requiring external services to be reachable at startup."""
    settings: Settings = app.state.settings
    app.state.dummy_password_hash = await hash_password(secrets.token_urlsafe(32))
    engine = create_engine(settings)
    app.state.session_factory = create_session_factory(engine)
    redis = create_redis(settings)
    broker = create_celery(settings)
    try:
        async with (
            create_s3_client(settings) as s3,
            httpx.AsyncClient(timeout=settings.embedding_timeout_seconds) as client,
            aclosing(create_llm(settings)) as llm,
            aclosing(create_utility_llm(settings, settings.llm_timeout_seconds)) as summary,
            aclosing(create_utility_llm(settings, settings.rewrite_timeout_seconds)) as rewriting,
            aclosing(create_utility_llm(settings, settings.rerank_timeout_seconds)) as reranking,
        ):
            app.state.storage = S3FileStorage(s3, settings.s3_bucket)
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
            app.state.dispatch_evaluation = partial(send_job, broker, task=EVALUATE)

            record = usage_recorder(app.state.session_factory)
            effort = settings.llm_utility_effort
            app.state.llm = LLMService(llm, record)
            app.state.summarizer = LLMService(summary, record)
            app.state.rewriter = LLMQueryRewriter(LLMService(rewriting, record), effort)
            app.state.reranker = LLMReranker(LLMService(reranking, record), effort)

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
        await redis.aclose()
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="KnowledgeHub AI", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(workspace_router, prefix="/api/v1")
    app.include_router(document_router, prefix="/api/v1")
    app.include_router(conversation_router, prefix="/api/v1")
    app.include_router(search_router, prefix="/api/v1")
    app.include_router(evaluation_router, prefix="/api/v1")
    return app
