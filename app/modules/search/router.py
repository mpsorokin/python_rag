from uuid import uuid4

from fastapi import APIRouter, Response

from app.api.docs import STREAM, errors
from app.api.limits import AskLimit, SearchLimit
from app.api.streaming import EventStream
from app.modules.search.schemas import (
    AskRequest,
    AskResponse,
    RetrievalResponse,
    SearchRequest,
    SearchResponse,
)
from app.modules.workspaces.dependencies import ViewerContext
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.providers.embeddings.base import EmbeddingError
from app.rag.pipeline import Pipeline
from app.rag.retrieval.service import Retrieval

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Search"])


@router.post(
    "/search",
    summary="Поиск по документам",
    dependencies=[SearchLimit],
    responses=errors(402, WorkspaceNotFoundError, 409, EmbeddingError),
)
async def search(body: SearchRequest, ctx: ViewerContext, retrieval: Retrieval) -> SearchResponse:
    """Ищет фрагменты без генерации ответа. Фильтры ограничивают область поиска.

    Пример — `{"query":"JWT","top_k":5}`
    """
    result = await retrieval.retrieve(ctx, body)
    return SearchResponse(items=result.items, degraded=result.degraded)


@router.post(
    "/retrieve",
    summary="Поиск с диагностикой этапов",
    dependencies=[SearchLimit],
    responses=errors(402, WorkspaceNotFoundError, 409, EmbeddingError),
)
async def retrieve(
    body: SearchRequest, ctx: ViewerContext, retrieval: Retrieval
) -> RetrievalResponse:
    """Возвращает результаты, позиции на этапах поиска и время каждого этапа в миллисекундах.

    Пример — `{"query":"JWT","filters":{"filename":"auth.md"}}`
    """
    return await retrieval.retrieve(ctx, body)


@router.post(
    "/ask",
    summary="Ответ по документам со ссылками на источники",
    dependencies=[AskLimit],
    responses=errors(402, WorkspaceNotFoundError, 409, 502, 503, 504),
)
async def ask(body: AskRequest, ctx: ViewerContext, pipeline: Pipeline) -> AskResponse:
    """Отвечает без истории чата. При нехватке данных возвращает статус insufficient_context.

    Пример — `{"question":"Сколько действует JWT?"}`
    """
    return await pipeline.ask(ctx, body)


@router.post(
    "/ask/stream",
    status_code=200,
    response_class=Response,
    summary="Потоковый ответ по документам",
    dependencies=[AskLimit],
    responses={**STREAM, **errors(WorkspaceNotFoundError)},
)
async def ask_stream(body: AskRequest, ctx: ViewerContext, pipeline: Pipeline) -> EventStream:
    """Передаёт события retrieval_started, sources, token и завершает поток событием completed
    или error.

    Пример — `{"question":"Сколько действует JWT?"}`
    """
    pipeline.check_question(body)
    return EventStream(lambda emit: pipeline.ask(ctx, body, emit=emit), uuid4())
