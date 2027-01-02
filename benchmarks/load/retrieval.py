"""Latency and recall of the application's retrievers on 1,000, 10,000 and 100,000 chunks.

Uses a disposable database and precomputed vectors, so no provider is called.
"""

import argparse
import asyncio
import json
from pathlib import Path
from statistics import mean
from time import perf_counter
from uuid import UUID, uuid4, uuid5

import numpy as np
from alembic import command
from alembic.config import Config
from pgvector.asyncpg import register_vector
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.session import create_engine, create_session_factory
from app.modules.search.schemas import SearchFilters
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Role
from app.providers.embeddings.base import EmbeddingBatch
from app.providers.embeddings.cache import MemoryEmbeddingCache
from app.providers.embeddings.providers import FakeEmbeddingProvider
from app.rag.embeddings import EmbeddingService
from app.rag.retrieval.base import Retriever
from app.rag.retrieval.hybrid import HybridRetriever
from app.rag.retrieval.keyword import KeywordRetriever
from app.rag.retrieval.vector import VectorRetriever
from tests.database import temporary_database

SIZES = (1_000, 10_000, 100_000)
QUERIES = 100
# The default retrieval_top_k.
CANDIDATES = 20
INDEX = "ix_document_chunks_embedding"


class KnownVectors(FakeEmbeddingProvider):
    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    async def embed_query(self, text: str) -> EmbeddingBatch:
        return EmbeddingBatch([self._vectors[text]], None)


async def ignore_usage(_: object) -> None: ...


async def load(
    engine: AsyncEngine,
    workspace: UUID,
    rows: list[tuple[str, str]],
    vectors: np.ndarray,
    first: int,
) -> None:
    """Copy published documents, one per article. Recreating the index is faster than filling it."""
    titles = [title for title, _ in rows]
    documents = {title: uuid5(workspace, f"{first}:{title}") for title in dict.fromkeys(titles)}
    numbers = dict.fromkeys(documents, 0)
    chunks = []
    for index, (title, text) in enumerate(rows):
        document = documents[title]
        chunk = (uuid5(workspace, str(first + index)), workspace, document, document)
        vector = vectors[index]
        chunks.append((*chunk, numbers[title], text, len(text) // 4, vector, "fake-shake256"))
        numbers[title] += 1
    async with engine.connect() as connection:
        raw = (await connection.get_raw_connection()).driver_connection
        assert raw is not None  # noqa: S101
        await register_vector(raw)
        definition = await raw.fetchval(f"SELECT pg_get_indexdef('{INDEX}'::regclass)")
        await raw.execute(f"DROP INDEX {INDEX}")
        await raw.execute(
            "INSERT INTO workspaces (id, name, settings, embedding_model) "
            "VALUES ($1, 'Load', '{}', 'fake-shake256') ON CONFLICT DO NOTHING",
            workspace,
        )
        await raw.copy_records_to_table(
            "documents",
            columns=["id", "workspace_id", "filename", "format", "size_bytes", "sha256"],
            records=[
                (id_, workspace, f"{title[:200]}.txt", "txt", 1, uuid4().hex * 2)
                for title, id_ in documents.items()
            ],
        )
        await raw.copy_records_to_table(
            "document_versions",
            columns=[
                "id",
                "workspace_id",
                "document_id",
                "number",
                "storage_key",
                "chunk_strategy",
                "chunk_size",
                "chunk_overlap",
            ],
            records=[(i, workspace, i, 1, "x", "fixed", 512, 64) for i in documents.values()],
        )
        await raw.copy_records_to_table(
            "document_chunks",
            columns=[
                "id",
                "workspace_id",
                "document_id",
                "document_version_id",
                "chunk_index",
                "content",
                "token_count",
                "embedding",
                "embedding_model",
            ],
            records=chunks,
        )
        await raw.execute(
            "UPDATE documents SET current_version_id = id WHERE current_version_id IS NULL"
        )
        await raw.execute("SET maintenance_work_mem = '2GB'")
        await raw.execute("SET max_parallel_maintenance_workers = 0")
        start = perf_counter()
        await raw.execute(definition)
        print(f"HNSW built in {perf_counter() - start:.1f} s", flush=True)
        await raw.execute("VACUUM ANALYZE document_chunks")
        await raw.execute("ANALYZE documents")
        # The application sends vectors as text and must not reuse the binary codec.
        await connection.invalidate()


async def measure(
    name: str,
    retriever: Retriever,
    workspace: UUID,
    queries: list[str],
    exact: list[set[UUID]] | None,
    clients: int,
) -> None:
    context = WorkspaceContext(workspace, Role.OWNER)
    slots = asyncio.Semaphore(clients)
    timings: list[float] = []

    async def one(query: str) -> list[UUID]:
        async with slots:
            start = perf_counter()
            found = await retriever.search(context, query, SearchFilters(), CANDIDATES)
            timings.append((perf_counter() - start) * 1000)
            return [hit.chunk_id for hit in found.hits]

    results = await asyncio.gather(*map(one, queries))
    recall = ""
    if exact:
        found = mean(len(set(r[:10]) & e) / 10 for r, e in zip(results, exact, strict=True))
        recall = f", Recall@10 {found:.3f}"
    p50, p95 = np.percentile(timings, [50, 95])
    print(f"  {name}, {clients} clients: p50 {p50:.1f} ms, p95 {p95:.1f} ms{recall}", flush=True)


async def compare(
    settings: Settings, rows: list[tuple[str, str]], data: np.ndarray, sizes: list[int]
) -> None:
    held_out = rows[-QUERIES:]
    # The vector comes from the whole passage. The words resemble a short question about it.
    queries = [f"{title}: {' '.join(text.split()[:8])}" for title, text in held_out]
    queries = [f"{query} {number}" for number, query in enumerate(queries)]
    vectors = dict(zip(queries, data[-QUERIES:].tolist(), strict=True))
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    embeddings = EmbeddingService(
        KnownVectors(vectors),
        MemoryEmbeddingCache(),
        ignore_usage,
        concurrency=20,
        batch_tokens=32_000,
        timeout=20,
    )
    vector, keyword = VectorRetriever(sessions, embeddings), KeywordRetriever(sessions)
    retrievers = {"vector": vector, "keyword": keyword, "hybrid": HybridRetriever(vector, keyword)}

    async def report(workspace: UUID, first: int, last: int) -> None:
        nearest = np.argsort(-(data[-QUERIES:] @ data[first:last].T), axis=1)[:, :10]
        exact = [{uuid5(workspace, str(first + int(i))) for i in row} for row in nearest]
        for name, retriever in retrievers.items():
            await measure("warmup " + name, retriever, workspace, queries[:20], None, 4)
            for clients in (1, 10):
                known = exact if name == "vector" else None
                await measure(name, retriever, workspace, queries, known, clients)

    try:
        workspace, loaded = uuid4(), 0
        for size in sizes:
            print(f"{size} chunks in one workspace")
            await load(engine, workspace, rows[loaded:size], data[loaded:size], loaded)
            loaded = size
            await report(workspace, 0, size)
        small = uuid4()
        print(f"1000 chunks beside {loaded} chunks of another workspace")
        await load(engine, small, rows[:1000], data[:1000], 0)
        await report(small, 0, 1000)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("embeddings", type=Path, help=".npy matrix of real embeddings")
    parser.add_argument("passages", type=Path, help="JSON lines with [title, text] per vector")
    parser.add_argument("--sizes", type=int, nargs="+", default=SIZES)
    args = parser.parse_args()
    count = max(args.sizes) + QUERIES
    matrix = np.load(args.embeddings, allow_pickle=False)[:count].astype(np.float32)
    with args.passages.open(encoding="utf-8") as lines:
        passages = [tuple(json.loads(line)) for line, _ in zip(lines, range(count), strict=False)]
    if matrix.shape != (count, 1024) or len(passages) != count:
        raise SystemExit(f"Expected {count} passages with 1024-dimensional vectors")
    order = np.random.default_rng(42).permutation(count)
    matrix = matrix[order]
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    with temporary_database() as database:
        config = Config("alembic.ini")
        config.attributes["database_url"] = database.database_url
        command.upgrade(config, "head")
        asyncio.run(compare(database, [passages[i] for i in order], matrix, args.sizes))
