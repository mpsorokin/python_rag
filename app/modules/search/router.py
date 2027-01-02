from uuid import uuid4

from fastapi import APIRouter, Response

from app.api.docs import STREAM, errors
from app.api.limits import AskLimit, SearchLimit
from app.api.streaming import EventStream
from app.db.session import Session
from app.modules.search import sql_agent
from app.modules.search.schemas import (
    AskRequest,
    AskResponse,
    RetrievalRequest,
    RetrievalResponse,
    SearchRequest,
    SearchResponse,
)
from app.modules.workspaces.dependencies import ViewerContext
from app.modules.workspaces.errors import ForbiddenError, WorkspaceNotFoundError
from app.modules.workspaces.models import Role
from app.providers.embeddings.base import EmbeddingError
from app.rag.pipeline import Pipeline
from app.rag.retrieval.service import Retrieval

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Search"])


@router.post("/sql", dependencies=[SearchLimit], responses=errors(400, WorkspaceNotFoundError))
async def corpus_query(
    body: sql_agent.CorpusQuestion, ctx: ViewerContext, session: Session
) -> sql_agent.CorpusAnswer:
    """Подсчитывает опубликованные документы, фрагменты, токены или байты по форматам.

    Пример — `{"question":"Сколько документов по форматам?"}`
    """
    return await sql_agent.summarize(ctx, body, session)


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
    responses=errors(402, ForbiddenError, WorkspaceNotFoundError, 409, EmbeddingError),
)
async def retrieve(
    body: RetrievalRequest, ctx: ViewerContext, retrieval: Retrieval
) -> RetrievalResponse:
    """Возвращает результаты, позиции на этапах поиска и время каждого этапа в миллисекундах.

    Владелец может изменить параметры одного запуска в Search Lab без записи настроек.

    Пример — `{"query":"JWT","options":{"search_mode":"keyword","reranking_enabled":false}}`
    """
    if body.options is not None and ctx.role != Role.OWNER:
        raise ForbiddenError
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
