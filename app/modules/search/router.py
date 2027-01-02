from uuid import uuid4

from fastapi import APIRouter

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
from app.rag.pipeline import Pipeline
from app.rag.retrieval.service import Retrieval

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Search"])


@router.post("/search", summary="Поиск по документам", dependencies=[SearchLimit])
async def search(body: SearchRequest, ctx: ViewerContext, retrieval: Retrieval) -> SearchResponse:
    result = await retrieval.retrieve(ctx, body)
    return SearchResponse(items=result.items, degraded=result.degraded)


@router.post("/retrieve", summary="Поиск с диагностикой этапов", dependencies=[SearchLimit])
async def retrieve(
    body: SearchRequest, ctx: ViewerContext, retrieval: Retrieval
) -> RetrievalResponse:
    return await retrieval.retrieve(ctx, body)


@router.post(
    "/ask", summary="Ответ по документам со ссылками на источники", dependencies=[AskLimit]
)
async def ask(body: AskRequest, ctx: ViewerContext, pipeline: Pipeline) -> AskResponse:
    return await pipeline.ask(ctx, body)


@router.post(
    "/ask/stream",
    status_code=200,
    response_class=EventStream,
    summary="Потоковый ответ по документам",
    dependencies=[AskLimit],
)
async def ask_stream(body: AskRequest, ctx: ViewerContext, pipeline: Pipeline) -> EventStream:
    pipeline.check_question(body)
    return EventStream(lambda emit: pipeline.ask(ctx, body, emit=emit), uuid4())
