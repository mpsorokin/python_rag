"""Measure retrieval on the mini dataset with the configured embedding provider.

The corpus is indexed into a disposable database on the configured PostgreSQL server.
Chunks and questions go to the provider and are billed.
"""

import argparse
import asyncio
import io
from hashlib import sha256
from pathlib import Path
from statistics import mean
from typing import BinaryIO

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.db.session import create_engine, create_session_factory
from app.modules.documents.models import DocumentChunk, IngestionJob, JobStatus
from app.modules.documents.service import create_document
from app.modules.documents.uploads import IncomingFile
from app.modules.search.schemas import SearchRequest
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Role, Workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.providers.storage.base import FileStorage
from app.rag.embeddings import create_embeddings
from app.rag.evaluation import load_questions, recall_at_k, reciprocal_rank, supports
from app.rag.ingestion import IngestionService
from app.rag.loaders.base import DocumentFormat
from app.rag.retrieval.vector import VectorRetriever
from tests.database import temporary_database

DATASET = Path("datasets/eval/mini")
K = 5


class MemoryStorage(FileStorage):
    def __init__(self) -> None:
        self._files: dict[str, bytes] = {}

    async def put(self, key: str, file: BinaryIO) -> None:
        self._files[key] = file.read()

    async def get(self, key: str) -> bytes:
        return self._files[key]

    async def delete_prefix(self, prefix: str) -> None:
        self._files = {k: v for k, v in self._files.items() if not k.startswith(prefix)}


async def run(settings: Settings, corpus: dict[str, bytes]) -> None:
    if settings.embedding_provider == "fake":
        print("WARNING: fake vectors carry no meaning. This run only checks the script.")
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    async with httpx.AsyncClient(timeout=settings.embedding_timeout_seconds) as client:
        embeddings = create_embeddings(settings, client, sessions)
        defaults = WorkspaceSettings()
        workspace = Workspace(
            name="quick-eval",
            settings=defaults.model_dump(mode="json"),
            embedding_model=embeddings.model_name,
        )
        async with sessions.begin() as session:
            session.add(workspace)
        ctx = WorkspaceContext(workspace.id, Role.OWNER)
        storage = MemoryStorage()
        ingestion = IngestionService(sessions, storage, embeddings)

        async def index(name: str, data: bytes) -> None:
            file = IncomingFile(
                filename=name,
                format=DocumentFormat.MARKDOWN,
                size=len(data),
                sha256=sha256(data).hexdigest(),
                file=io.BytesIO(data),
            )
            async with sessions() as session:
                _, job_id = await create_document(session, storage, ctx, None, file)
            await ingestion.run(job_id)
            async with sessions() as session:
                job = await session.get_one(IngestionJob, job_id)
            if job.status != JobStatus.READY:
                reason = job.error_message or "temporary failure, retry the evaluation later"
                raise SystemExit(f"Indexing {name} failed: {reason}")

        try:
            for name, data in corpus.items():
                await index(name, data)
            async with sessions() as session:
                chunks = await session.scalar(
                    select(func.count())
                    .select_from(DocumentChunk)
                    .where(DocumentChunk.workspace_id == workspace.id)
                )
            recalls, ranks = [], []
            # Recall is undefined for questions without evidence.
            for item in load_questions(DATASET / "questions.jsonl"):
                if not item.answerable:
                    continue
                async with sessions() as session:
                    request = SearchRequest(query=item.question)
                    result = await VectorRetriever(session, embeddings).retrieve(ctx, request)
                relevant = [
                    {
                        hit.rank
                        for hit in result.items
                        if supports(evidence, hit.filename, hit.content)
                    }
                    for evidence in item.evidence
                ]
                recalls.append(recall_at_k(relevant, K))
                ranks.append(reciprocal_rank(relevant))
                if recalls[-1] < 1:
                    print(f"{item.id} missed in top {K}: {item.question}")
        finally:
            await engine.dispose()

    print(
        f"{embeddings.model_name}, {defaults.chunk_strategy} "
        f"{defaults.chunk_size}/{defaults.chunk_overlap}, {chunks} chunks, "
        f"{len(recalls)} questions\n"
        f"Recall@{K} {mean(recalls):.3f}, MRR@{defaults.retrieval_top_k} {mean(ranks):.3f}"
    )


def main() -> None:
    corpus = {path.name: path.read_bytes() for path in sorted((DATASET / "corpus").glob("*.md"))}
    with temporary_database() as settings:
        config = Config("alembic.ini")
        config.attributes["database_url"] = settings.database_url
        command.upgrade(config, "head")
        # The helper selects the fake provider for tests.
        provider = get_settings().embedding_provider
        asyncio.run(run(settings.model_copy(update={"embedding_provider": provider}), corpus))


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    main()
