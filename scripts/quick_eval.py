"""Compare retrieval configurations on the mini dataset with the configured providers.

The corpus is indexed into a disposable database on the configured PostgreSQL server.
Chunks and questions go to the embedding provider and the utility model and are billed.
"""

import argparse
import asyncio
import io
from collections.abc import Iterable
from contextlib import aclosing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from statistics import mean, quantiles
from typing import Any, BinaryIO

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory
from app.modules.documents.models import DocumentChunk, IngestionJob, JobStatus
from app.modules.documents.service import create_document
from app.modules.documents.uploads import IncomingFile
from app.modules.search.schemas import SearchRequest
from app.modules.usage.models import LLMUsage
from app.modules.usage.service import usage_recorder
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Role, Workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.providers.llm.factory import create_utility_llm
from app.providers.recipients import Recipient
from app.providers.storage.base import FileStorage
from app.rag.embeddings import create_embeddings
from app.rag.evaluation import (
    EvalQuestion,
    load_questions,
    recall_at_k,
    reciprocal_rank,
    supports,
)
from app.rag.generation import LLMService
from app.rag.ingestion import IngestionService
from app.rag.loaders.base import DocumentFormat
from app.rag.reranking import LLMReranker
from app.rag.retrieval.service import RetrievalService
from app.rag.rewriting import LLMQueryRewriter
from benchmarks.llm_models import Pacer
from tests.database import temporary_database

DATASET = Path("datasets/eval/mini")
K = 5
# Model calls overlap. Searches without them run one at a time, so that latency is not queueing.
CONCURRENCY = 8


def _configuration(mode: str, rerank: bool, rewrite: bool) -> dict[str, Any]:
    return {
        "search_mode": mode,
        "reranking_enabled": rerank,
        "query_rewriting_enabled": rewrite,
    }


CONFIGURATIONS = {
    "A": _configuration("vector", False, False),
    "B": _configuration("hybrid", False, False),
    "C": _configuration("hybrid", True, False),
    "D": _configuration("hybrid", True, True),
    # These need no embeddings, so they also work with the fake provider.
    "keyword": _configuration("keyword", False, False),
    "keyword+rewrite": _configuration("keyword", False, True),
    "keyword+rerank": _configuration("keyword", True, False),
    "keyword+both": _configuration("keyword", True, True),
}


@dataclass(frozen=True)
class Outcome:
    question: EvalQuestion
    recall: float
    reciprocal_rank: float
    latency_ms: float
    degraded: bool
    rewritten: str | None


@dataclass(frozen=True)
class Run:
    name: str
    outcomes: list[Outcome]
    cost: Decimal

    def row(self) -> str:
        latencies = [item.latency_ms for item in self.outcomes]
        return (
            f"| {self.name} | {mean(item.recall for item in self.outcomes):.3f} "
            f"| {mean(item.reciprocal_rank for item in self.outcomes):.3f} "
            f"| {quantiles(latencies, n=2)[0]:.0f} / {quantiles(latencies, n=20)[-1]:.0f} "
            f"| {self.cost / len(self.outcomes) * 1000:.3f} "
            f"| {sum(item.degraded for item in self.outcomes)} |"
        )


class MemoryStorage(FileStorage):
    def __init__(self) -> None:
        self._files: dict[str, bytes] = {}

    async def put(self, key: str, file: BinaryIO) -> None:
        self._files[key] = file.read()

    async def get(self, key: str) -> bytes:
        return self._files[key]

    async def delete_prefix(self, prefix: str) -> None:
        self._files = {k: v for k, v in self._files.items() if not k.startswith(prefix)}


class Evaluation:
    def __init__(
        self,
        settings: Settings,
        sessions: async_sessionmaker[AsyncSession],
        http: httpx.AsyncClient,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._http = http

    @property
    def context(self) -> WorkspaceContext:
        return self._ctx

    async def prepare(self, corpus: dict[str, bytes]) -> None:
        embeddings = create_embeddings(self._settings, self._http, self._sessions)
        workspace = Workspace(
            name="quick-eval",
            settings=WorkspaceSettings().model_dump(mode="json"),
            embedding_model=embeddings.model_name,
            # The corpus is fictional.
            data_recipients=list(Recipient),
        )
        async with self._sessions.begin() as session:
            session.add(workspace)
        self._ctx = WorkspaceContext(workspace.id, Role.OWNER)
        storage = MemoryStorage()
        ingestion = IngestionService(self._sessions, storage, embeddings)
        for name, data in corpus.items():
            file = IncomingFile(
                filename=name,
                format=DocumentFormat.MARKDOWN,
                size=len(data),
                sha256=sha256(data).hexdigest(),
                file=io.BytesIO(data),
            )
            async with self._sessions() as session:
                _, job_id = await create_document(session, storage, self._ctx, None, file)
            await ingestion.run(job_id)
            async with self._sessions() as session:
                job = await session.get_one(IngestionJob, job_id)
            if job.status != JobStatus.READY:
                reason = job.error_message or "temporary failure, retry the evaluation later"
                raise SystemExit(f"Indexing {name} failed: {reason}")
        async with self._sessions() as session:
            chunks = await session.scalar(select(func.count()).select_from(DocumentChunk))
        print(f"{embeddings.model_name}, {chunks} chunks, {self._settings.llm_utility_model}")

    async def measure(self, name: str, questions: list[EvalQuestion], pacer: Pacer) -> Run:
        configuration = CONFIGURATIONS[name]
        async with self._sessions.begin() as session:
            workspace = await session.get_one(Workspace, self._ctx.workspace_id)
            workspace.settings = WorkspaceSettings(**configuration).model_dump(mode="json")
        spent = await self._spent()
        calls = configuration["reranking_enabled"] + configuration["query_rewriting_enabled"]
        slots = asyncio.Semaphore(CONCURRENCY if calls else 1)
        # A new service starts with an empty cache of query vectors.
        embeddings = create_embeddings(self._settings, self._http, self._sessions)
        settings, record = self._settings, usage_recorder(self._sessions)
        async with (
            aclosing(create_utility_llm(settings, settings.rewrite_timeout_seconds)) as rewriting,
            aclosing(create_utility_llm(settings, settings.rerank_timeout_seconds)) as reranking,
        ):
            rewriter = LLMQueryRewriter(LLMService(rewriting, record), settings.llm_utility_effort)
            reranker = LLMReranker(LLMService(reranking, record), settings.llm_utility_effort)

            async def ask(question: EvalQuestion) -> Outcome:
                async with slots:
                    for _ in range(calls):
                        await pacer.wait()
                    async with self._sessions() as session:
                        result = await RetrievalService(
                            session, self._sessions, embeddings, rewriter, reranker, settings
                        ).retrieve(self._ctx, SearchRequest(query=question.question))
                relevant = [
                    {
                        hit.rank
                        for hit in result.items
                        if supports(evidence, hit.filename, hit.content)
                    }
                    for evidence in question.evidence
                ]
                return Outcome(
                    question,
                    recall_at_k(relevant, K),
                    reciprocal_rank(relevant),
                    result.timings_ms.total,
                    bool(result.degraded),
                    result.rewritten_query,
                )

            outcomes = await asyncio.gather(*(ask(question) for question in questions))
        return Run(name, outcomes, await self._spent() - spent)

    async def _spent(self) -> Decimal:
        async with self._sessions() as session:
            return await session.scalar(select(func.sum(LLMUsage.cost_usd))) or Decimal(0)


def report(runs: Iterable[Run]) -> None:
    runs = list(runs)
    print(
        f"\n| Configuration | Recall@{K} | MRR@{WorkspaceSettings().retrieval_top_k} "
        "| Latency p50 / p95, ms | USD per 1,000 queries | Degraded |\n"
        "|---|---:|---:|---:|---:|---:|"
    )
    print("\n".join(run.row() for run in runs))
    print("\nRank of the first relevant chunk where it is not first everywhere, 0 if not found:")
    for items in zip(*(run.outcomes for run in runs), strict=True):
        ranks = [round(1 / item.reciprocal_rank) if item.reciprocal_rank else 0 for item in items]
        if set(ranks) != {1}:
            places = ", ".join(f"{run.name} {rank}" for run, rank in zip(runs, ranks, strict=True))
            print(f"{items[0].question.id} {items[0].question.question}\n    {places}")
            for query in dict.fromkeys(item.rewritten for item in items if item.rewritten):
                print(f"    -> {query}")


async def run(
    settings: Settings, corpus: dict[str, bytes], names: list[str], repeat: int, per_minute: float
) -> None:
    if settings.embedding_provider == "fake":
        print("WARNING: fake vectors carry no meaning. Only keyword configurations are measured.")
    # Recall is undefined for questions without evidence.
    questions = [item for item in load_questions(DATASET / "questions.jsonl") if item.answerable]
    engine = create_engine(settings)
    try:
        async with httpx.AsyncClient(timeout=settings.embedding_timeout_seconds) as http:
            evaluation = Evaluation(settings, create_session_factory(engine), http)
            await evaluation.prepare(corpus)
            pacer = Pacer(per_minute)
            report(
                [
                    await evaluation.measure(name, questions, pacer)
                    for name in names
                    for _ in range(repeat)
                ]
            )
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "configurations", nargs="*", default=["A", "B", "C", "D"], help=", ".join(CONFIGURATIONS)
    )
    parser.add_argument("--repeat", type=int, default=1, help="Runs of each configuration")
    parser.add_argument("--rpm", type=float, default=30, help="Model requests per minute")
    args = parser.parse_args()
    if unknown := set(args.configurations) - set(CONFIGURATIONS):
        parser.error(f"unknown configuration: {', '.join(sorted(unknown))}")
    configure_logging("WARNING")
    corpus = {path.name: path.read_bytes() for path in sorted((DATASET / "corpus").glob("*.md"))}
    with temporary_database() as settings:
        config = Config("alembic.ini")
        config.attributes["database_url"] = settings.database_url
        command.upgrade(config, "head")
        # The helper selects offline providers for tests.
        configured = get_settings()
        settings = settings.model_copy(
            update={
                "embedding_provider": configured.embedding_provider,
                "llm_utility_model": configured.llm_utility_model,
            }
        )
        asyncio.run(run(settings, corpus, args.configurations, args.repeat, args.rpm))


if __name__ == "__main__":
    main()
