# Cosine search with pgvector

**Decision.** Use HNSW for the shared index. With 10,000 rows, it returned 997 of the 1,000 neighbors from exact search. Its p95 was 2.45 ms, compared with 6.55 ms for exact search. IVFFlat saved 0.92 ms at p95 but missed 24 more neighbors and needs a representative set of rows at build time. For small or very selective searches, PostgreSQL can choose an exact scan. At 1,000 rows its median was comparable to HNSW.

## Results

One local run on 2027-01-01. The [full plans and timings](vector-index-plans.txt) include an additional check of the application query.

| Vectors | Method | Recall@10 | p50, ms | p95, ms | Build, s | Index, MiB |
|---:|---|---:|---:|---:|---:|---:|
| 1,000 | Exact | 1.000 | 0.93 | 1.21 | — | — |
| 1,000 | HNSW | 1.000 | 0.95 | 1.14 | 0.163 | 7.82 |
| 1,000 | IVFFlat | 0.890 | 0.71 | 0.94 | 0.057 | 8.07 |
| 10,000 | Exact | 1.000 | 5.66 | 6.55 | — | — |
| 10,000 | HNSW | 0.997 | 1.62 | 2.45 | 2.455 | 78.13 |
| 10,000 | IVFFlat | 0.973 | 1.21 | 1.53 | 0.925 | 78.91 |
| 100,000 | Exact | 1.000 | 57.58 | 77.40 | — | — |
| 100,000 | HNSW | 0.991 | 2.47 | 3.36 | 47.102 | 781.26 |
| 100,000 | IVFFlat | 0.930 | 5.03 | 11.09 | 6.093 | 783.73 |

The rows for 100,000 come from a separate run on 2027-01-02 with a second shard, a new shuffle, 2 GiB of temporary buffers and maintenance memory, and 316 lists with 18 probes for IVFFlat. At this size HNSW is faster than IVFFlat and finds more neighbors. The decision stands. [Performance under load](performance.md) repeats the measurement through the application and has the commands.

The index benchmark measures client round trips to PostgreSQL over loopback, including query vector transfer and reading the top ten IDs. It excludes text embedding, HTTP, workspace authorization and joins. Recall measures overlap with exact neighbors. It cannot establish relevance to user questions or compare embedding providers.

## Method

- Intel Core Ultra 9 275HX, Windows host, Docker Desktop Linux with 24 logical CPUs and about 15.3 GiB of RAM visible to PostgreSQL. PostgreSQL 18.7, pgvector 1.0.0, shared buffers 128 MiB, temporary buffers 256 MiB, maintenance work memory 128 MiB, parallel index workers disabled.
- The [Cohere Russian Wikipedia shard](https://huggingface.co/datasets/CohereLabs/wikipedia-2023-11-embed-multilingual-v3/blob/ade45fb52bd549f5e8c065636fe4160a43c2af36/ru/0137.parquet) supplies 1,024-dimensional multilingual embeddings. The first 10,100 rows cover 614 titles. Taking the final 100 consecutive rows as queries would cover only six titles. Shuffling first with NumPy seed 42 gives 100 held-out passages from 79 titles.
- Normalize to unit length and add independent Gaussian noise with standard deviation 0.001 per coordinate to corpus rows only. The first 1,000 rows form a subset of the 10,000. Both runs use the same held-out queries.
- Bulk load each scale into a fresh temporary table with inline vector storage, run `ANALYZE`, then measure exact search before building either index. Build and drop one index at a time. HNSW uses `m=16`, `ef_construction=64`, `ef_search=100`. IVFFlat uses 32 lists and 6 probes at 1,000 rows, 100 lists and 10 probes at 10,000.
- Each method has 10 warmups followed by `EXPLAIN (ANALYZE, BUFFERS)` and 100 timed requests with one client. Report the mean intersection size divided by ten. Build time includes `CREATE INDEX` and size comes from `pg_relation_size`. Cache state, index construction and host load can change these numbers.
- At 1,000 rows, PostgreSQL preferred a sequential scan for HNSW. The benchmark disables sequential scans only during the two small index measurements. At 10,000 rows the planner independently chose each vector index with `ORDER BY embedding <=> $1 LIMIT $2`. The script fails if the index plan is absent.

## Application query

In a separate disposable database with migration `0003`, the same 10,000 passages were assigned to 614 published documents in one workspace. The third held-out passage supplied the query vector through a test provider. All ten hits for this passage about a hygrometer came from the corresponding article. The application SQL used `ix_document_chunks_embedding` followed by `ix_documents_current_version_id` and took 1.311 ms in one warm plan. The composite foreign keys make a join on the current version ID sufficient. Joining again on document ID led the planner to underestimate the number of eligible chunks.

[pgvector filtering](https://github.com/pgvector/pgvector#filtering) can discard candidates after the index scan. The API sets `hnsw.iterative_scan = strict_order` locally. If the result is short, an exact sort repeats the same eligibility checks. A separate integration test [checks a configured top five](../../tests/integration/test_search.py) for six eligible chunks alongside 1,001 closer chunks from another workspace.

## Reproduce

Run from the repository root with the development dependencies, a configured `.env` and PostgreSQL with the vector extension installed. The conversion step uses DuckDB only to read Parquet. Save the two data files outside the repository.

```bash
curl -fL https://huggingface.co/datasets/CohereLabs/wikipedia-2023-11-embed-multilingual-v3/resolve/ade45fb52bd549f5e8c065636fe4160a43c2af36/ru/0137.parquet -o ../ru.parquet
uv run --with duckdb python -c "import duckdb,numpy as np; p=duckdb.read_parquet('../ru.parquet'); np.save('../ru.npy',np.stack(p.select('emb').limit(10100).fetchnumpy()['emb']))"
uv run python -m benchmarks.vector_index ../ru.npy
```

The Parquet file has SHA-256 `c7c9533ed72ddf55a58be01909940b8b049a0eff8f2391036662af0ece74cd30`. The script uses temporary tables only. It also accepts another float matrix of at least 10,100 rows and exactly 1,024 columns.
