"""Compare pgvector cosine indexes on held-out, precomputed embeddings."""

import argparse
import asyncio
import math
import re
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np
from pgvector import Vector
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import get_settings
from app.db.session import create_engine

TOP_K = 10
QUERIES = 100
SIZES = (1_000, 10_000)
SEARCH = "SELECT id FROM vector_bench ORDER BY embedding <=> $1 LIMIT $2"


async def measure(
    conn: AsyncConnection, queries: list[str], reference: list[set[int]] | None
) -> list[set[int]]:
    for query in queries[:10]:
        await conn.exec_driver_sql(SEARCH, (query, TOP_K))
    plan = await conn.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + SEARCH, (queries[0], TOP_K))
    rendered = "\n".join(plan.scalars())
    # Omit the literal 1024 coordinates.
    print(re.sub(r"'\[.*?\]'", "'[...]'", rendered))
    if reference is not None and "Index Scan using bench_idx" not in rendered:
        raise RuntimeError("Planner did not use the index")

    timings, results = [], []
    for query in queries:
        start = perf_counter()
        rows = await conn.exec_driver_sql(SEARCH, (query, TOP_K))
        results.append(set(rows.scalars()))
        timings.append((perf_counter() - start) * 1000)
    recall = mean(
        len(actual & exact) / TOP_K
        for actual, exact in zip(results, reference or results, strict=True)
    )
    p50, p95 = np.percentile(timings, [50, 95])
    print(f"Recall@{TOP_K} {recall:.3f}, p50 {p50:.2f} ms, p95 {p95:.2f} ms\n")
    return results


async def compare(conn: AsyncConnection, rows: list[tuple[int, str]], queries: list[str]) -> None:
    print(f"\n{len(rows)} vectors")
    await conn.exec_driver_sql(
        "CREATE TEMP TABLE vector_bench (id int, embedding vector(1024)) ON COMMIT DROP"
    )
    # Keep vector pages in the planner's cost estimate instead of hiding them in TOAST.
    await conn.exec_driver_sql("ALTER TABLE vector_bench ALTER embedding SET STORAGE PLAIN")
    await conn.exec_driver_sql("INSERT INTO vector_bench VALUES ($1, $2)", rows)
    await conn.exec_driver_sql("ANALYZE vector_bench")
    print("Exact")
    exact = await measure(conn, queries, None)
    if len(rows) == 1_000:
        # At this scale the planner prefers a sequential scan even with an index.
        await conn.exec_driver_sql("SET LOCAL enable_seqscan = off")
    lists = round(math.sqrt(len(rows)))
    probes = round(math.sqrt(lists))
    await conn.exec_driver_sql(f"SET LOCAL ivfflat.probes = {probes}")
    for method, sql in (
        ("HNSW", "hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=64)"),
        (
            f"IVFFlat ({lists=}, {probes=})",
            f"ivfflat (embedding vector_cosine_ops) WITH (lists={lists})",
        ),
    ):
        start = perf_counter()
        await conn.exec_driver_sql("CREATE INDEX bench_idx ON vector_bench USING " + sql)
        seconds = perf_counter() - start
        size = (
            await conn.exec_driver_sql("SELECT pg_relation_size('pg_temp.bench_idx')")
        ).scalar_one()
        print(f"{method} built in {seconds:.3f} s, {size / 2**20:.2f} MiB")
        await measure(conn, queries, exact)
        await conn.exec_driver_sql("DROP INDEX pg_temp.bench_idx")


async def run(path: Path) -> None:
    data = np.load(path, allow_pickle=False)[: max(SIZES) + QUERIES].astype(np.float32)
    if data.shape != (max(SIZES) + QUERIES, 1024) or not np.isfinite(data).all():
        raise ValueError("Expected at least 10100 finite 1024-dimensional vectors")
    # Neighboring Wikipedia paragraphs tend to be from the same article. Shuffle
    # before holding out the same disjoint queries for both corpus sizes.
    rng = np.random.default_rng(42)
    data = data[rng.permutation(len(data))]
    norms = np.linalg.norm(data, axis=1, keepdims=True)
    if not norms.all():
        raise ValueError("Cosine search excludes zero vectors")
    data /= norms
    data[:-QUERIES] += rng.normal(0, 0.001, data[:-QUERIES].shape)
    rows = [(i, Vector(v).to_text()) for i, v in enumerate(data[:-QUERIES])]
    queries = [Vector(v).to_text() for v in data[-QUERIES:]]
    engine = create_engine(get_settings())
    try:
        for size in SIZES:
            async with engine.begin() as conn:
                version = await conn.exec_driver_sql(
                    "SELECT version(), extversion, current_setting('shared_buffers') "
                    "FROM pg_extension WHERE extname='vector'"
                )
                print(version.one())
                await conn.exec_driver_sql("SET temp_buffers = '256MB'")
                await conn.exec_driver_sql("SET LOCAL maintenance_work_mem = '128MB'")
                await conn.exec_driver_sql("SET LOCAL max_parallel_maintenance_workers = 0")
                await conn.exec_driver_sql("SET LOCAL hnsw.ef_search = 100")
                await compare(conn, rows[:size], queries)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("embeddings", type=Path, help="Numpy .npy matrix of real embeddings")
    asyncio.run(run(parser.parse_args().embeddings))
