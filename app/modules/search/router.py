from fastapi import APIRouter

from app.db.session import Session
from app.modules.search.schemas import RetrievalResponse, SearchRequest, SearchResponse
from app.modules.workspaces.dependencies import ViewerContext
from app.rag.embeddings import Embeddings
from app.rag.retrieval.vector import VectorRetriever

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Search"])


@router.post("/search", summary="Семантический поиск по документам")
async def search(
    body: SearchRequest, ctx: ViewerContext, session: Session, embeddings: Embeddings
) -> SearchResponse:
    result = await VectorRetriever(session, embeddings).retrieve(ctx, body)
    return SearchResponse(items=result.items)


@router.post("/retrieve", summary="Поиск с диагностикой этапов")
async def retrieve(
    body: SearchRequest, ctx: ViewerContext, session: Session, embeddings: Embeddings
) -> RetrievalResponse:
    return await VectorRetriever(session, embeddings).retrieve(ctx, body)
