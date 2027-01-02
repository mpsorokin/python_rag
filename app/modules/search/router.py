from fastapi import APIRouter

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


@router.post("/search", summary="Поиск по документам")
async def search(body: SearchRequest, ctx: ViewerContext, retrieval: Retrieval) -> SearchResponse:
    result = await retrieval.retrieve(ctx, body)
    return SearchResponse(items=result.items, degraded=result.degraded)


@router.post("/retrieve", summary="Поиск с диагностикой этапов")
async def retrieve(
    body: SearchRequest, ctx: ViewerContext, retrieval: Retrieval
) -> RetrievalResponse:
    return await retrieval.retrieve(ctx, body)


@router.post("/ask", summary="Ответ по документам со ссылками на источники")
async def ask(body: AskRequest, ctx: ViewerContext, pipeline: Pipeline) -> AskResponse:
    return await pipeline.ask(ctx, body)
