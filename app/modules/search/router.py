from fastapi import APIRouter

from app.db.session import Session
from app.modules.search.schemas import (
    AskRequest,
    AskResponse,
    RetrievalResponse,
    SearchRequest,
    SearchResponse,
)
from app.modules.workspaces.dependencies import ViewerContext
from app.providers.cache.base import RequestCache
from app.rag.embeddings import Embeddings
from app.rag.pipeline import Pipeline
from app.rag.retrieval.vector import VectorRetriever

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Search"])


@router.post("/search", summary="Семантический поиск по документам")
async def search(
    body: SearchRequest,
    ctx: ViewerContext,
    session: Session,
    embeddings: Embeddings,
    cache: RequestCache,
) -> SearchResponse:
    result = await VectorRetriever(session, embeddings, cache).retrieve(ctx, body)
    return SearchResponse(items=result.items)


@router.post("/retrieve", summary="Поиск с диагностикой этапов")
async def retrieve(
    body: SearchRequest,
    ctx: ViewerContext,
    session: Session,
    embeddings: Embeddings,
    cache: RequestCache,
) -> RetrievalResponse:
    return await VectorRetriever(session, embeddings, cache).retrieve(ctx, body)


@router.post("/ask", summary="Ответ по документам со ссылками на источники")
async def ask(body: AskRequest, ctx: ViewerContext, pipeline: Pipeline) -> AskResponse:
    return await pipeline.ask(ctx, body)
