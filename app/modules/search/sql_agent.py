"""Natural language to read-only aggregate queries over a workspace's published corpus."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.modules.documents.models import Document, DocumentChunk
from app.modules.workspaces.dependencies import WorkspaceContext


class CorpusQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=256)


type Metric = Literal["documents", "chunks", "tokens", "bytes"]


class CorpusAnswer(BaseModel):
    metric: Metric
    total: int
    by_format: dict[str, int]


_METRICS: dict[Metric, str] = {
    "documents": r"documents?|files?|документ(?:ов|а|ы)?|файл(?:ов|а|ы)?",
    "chunks": r"chunks?|passages?|фрагмент(?:ов|а|ы)?|чанк(?:ов|а|и)?",
    "tokens": r"tokens?|токен(?:ов|а|ы)?",
    "bytes": r"bytes?|байт(?:ов|а)?",
}


def parse_metric(question: str) -> Metric:
    words = " ".join(question.casefold().split()).removesuffix("?").strip()
    for metric, pattern in _METRICS.items():
        if re.fullmatch(
            rf"(?:how many |count |number of |сколько |число |количество )"
            rf"(?:published |опубликованных )?(?:{pattern})"
            r"(?: are there| in the workspace| в пространстве)?"
            r"(?: by format| per format| по форматам)?",
            words,
        ):
            return metric
    raise AppError("Ask how many documents, chunks, tokens or bytes, optionally by format")


async def summarize(
    ctx: WorkspaceContext, body: CorpusQuestion, session: AsyncSession
) -> CorpusAnswer:
    metric = parse_metric(body.question)
    # No user-supplied SQL, identifiers, operators or join conditions reach the database.
    aggregate = {
        "documents": func.count(Document.id),
        "bytes": func.sum(Document.size_bytes),
        "chunks": func.count(DocumentChunk.id),
        "tokens": func.sum(DocumentChunk.token_count),
    }[metric]
    query = (
        select(Document.format, aggregate)
        .select_from(Document)
        .where(Document.workspace_id == ctx.workspace_id, Document.current_version_id.is_not(None))
        .group_by(Document.format)
    )
    if metric in {"tokens", "chunks"}:
        query = query.join(
            DocumentChunk, DocumentChunk.document_version_id == Document.current_version_id
        ).where(DocumentChunk.workspace_id == ctx.workspace_id)
    rows = await session.execute(query)
    values = {fmt.value: int(value) for fmt, value in rows}
    return CorpusAnswer(metric=metric, total=sum(values.values()), by_format=values)
