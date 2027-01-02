# Performance under load

**Result.** In the stub test with raised rate limits, all 160 requests at 20 concurrent users completed. With provider limits enforced, some requests were rejected. Two targets are missed. The first token takes more than 3 seconds at p95, because LLM reranking runs before the answer. Hybrid search exceeds 500 ms on 100,000 chunks, because PostgreSQL has to rank every chunk that contains a common word.

## Targets

| Target at p95 | Measured | Met |
|---|---|---|
| CRUD ≤ 200 ms | 30 to 94 ms with 20 users beside 10 parallel questions | Yes |
| Vector search ≤ 300 ms | 11 ms with one client and 29 ms with ten, on 100,000 chunks | Yes |
| Hybrid search ≤ 500 ms | 89 to 106 ms on 10,000 chunks, **846 to 915 ms on 100,000** | Only up to 10,000 |
| First token ≤ 3 s | **5.1 to 5.9 s** with the stub and **4.0 s** with the real model | No |
| Full answer ≤ 15 s | 5.4 to 6.2 s. **66 s until the error when the provider stops responding** | Yes while the provider responds |

### Why the targets are missed

**First token.** Reranking and generation each take about 1.9 s on average and run one after the other. Together they make up 94% of the time, and the database search 0.2%. Without reranking the p95 falls to 3.2 s with the stub, which is still slightly above the target because of the tail of a single call at medium effort. Options, in order of effect: a dedicated rerank model, `reranking_enabled: false` for a workspace, or low effort for reranking. Each changes the quality of the answers and needs an evaluation run first.

**Hybrid search on 100,000 chunks.** The vector part takes 11 ms. If no chunk contains all words, the keyword search looks for any of them. In the slowest query a common word matched 42,633 chunks. `ts_rank` reads the search vector of each one, 512,000 buffers in total. Disabling JIT changed nothing. Skipping very common words or a BM25 index would help, but both change the ranking and need an evaluation. The problem depends on the size of a single workspace: with 1,000 chunks beside 100,000 foreign ones the hybrid p95 is 16 ms.

**Provider that accepts requests and never answers.** The error, or the answer of a fallback model, arrives after `LLM_TIMEOUT_SECONDS`, 60 by default, plus the 6 seconds of reranking. Lowering it bounds the wait but cuts off long answers. After the first failures the circuit breaker answers within seconds.

## 1. Parallel questions

Locust keeps the given number of users asking over SSE without pauses. Every question is new, so caches do not help.

| Users | Answers | First token p50 / p95, s | Full answer p50 / p95, s | Answers per second |
|---:|---:|---:|---:|---:|
| 1 | 15 | 3.5 / 5.9 | 3.8 / 6.2 | 0.2 |
| 5 | 55 | 3.4 / 5.5 | 3.7 / 5.7 | 1.3 |
| 10 | 85 | 3.6 / 5.1 | 3.8 / 5.4 | 2.4 |
| 20 | 160 | 3.6 / 5.4 | 3.9 / 5.6 | 4.4 |
| 5, reranking off | 96 | 1.7 / 3.2 | 2.0 / 3.5 | 2.3 |

No request failed. With 15 to 160 answers per row, differences of a second at p95 are noise.

`/metrics` shows where the time goes:

| Stage | Mean, ms | Share |
|---|---:|---:|
| Generation | 1,913 | 48.8% |
| Reranking | 1,782 | 45.4% |
| Query embedding | 219 | 5.6% |
| Database search | 7 | 0.2% |
| Context and citation checks | < 1 | 0.0% |

### With the limit of a MiniMax account

The runs above lift the outgoing limit to measure the service itself. With the test limit of 200 calls per minute and 20 users asking without pauses, 130 of 184 questions were answered in 60 seconds, with a first token after 5.7 s p50 and 9.7 s p95. The others failed with `llm_busy` after waiting up to five seconds for a slot. Every question needs two calls, so **one account serves about 100 questions per minute**. This limit is reached long before the limits of the service. When the limit is tight, reranking is skipped first. An M Plan key may allow even fewer calls, so the default is now `MINIMAX_RPM=100`, about 50 questions per minute. That setting was not measured.

## 2. Bulk upload

200 Markdown files of 40 chunks each, while five users keep asking.

| | First token p50 / p95, s | Full answer p50 / p95, s |
|---|---:|---:|
| Before the upload | 3.8 / 5.3 | 4.1 / 5.5 |
| During the upload | 3.5 / 5.5 | 3.8 / 5.8 |

The API accepted all files in 2.2 s. The queue peaked at 195 jobs and was empty after 69 s, about three documents per second with two worker processes. Indexing did not slow down the answers.

## 3. Search on 1,000, 10,000 and 100,000 chunks

The retrievers of the application with their permission filters, joins and sorting. The query vector is known in advance, so the time excludes the embedding call.

| Chunks | Vector p95, 1 / 10 clients | Recall@10 | Keyword p95, 1 / 10 clients | Hybrid p95, 1 / 10 clients |
|---:|---:|---:|---:|---:|
| 1,000 | 7 / 47 ms | 1.000 | 14 / 36 ms | 13 / 133 ms |
| 10,000 | 8 / 48 ms | 0.998 | 86 / 91 ms | 89 / 106 ms |
| 100,000 | 11 / 29 ms | 0.989 | 876 / 984 ms | **915 / 846 ms** |
| 1,000 beside 100,000 of another workspace | 10 / 51 ms | 1.000 | 15 / 36 ms | 16 / 127 ms |

Recall compares the first ten hits with an exact search in NumPy. With ten clients the single Python process of the benchmark also takes a share of the time. The [index comparison](vector-index.md) covers the indexes alone.

## 4. Cold and warm cache

30 questions, five at a time.

| Run | p50 / p95, s | Cache hits |
|---|---:|---|
| Cold | 3.62 / 5.45 | Workspace settings only |
| Repeated | 0.02 / 0.02 | 29 of 29 answers, 30 of 30 passage lists |
| After one document was added | 3.73 / 5.72 | 30 of 30 query vectors. Answers and passages were invalidated |

One cold answer was not stored, because reranking had timed out, and took 1.6 s when repeated.

## 5. Provider outage

| Provider | Fallback | First five requests | Next ten, circuit open |
|---|---|---|---|
| Returns 503 | None (default) | 503 after 1.7 s p50, 1.9 s max | 503 after 0.2 s p50, 0.4 s max |
| Never answers | None (default) | 504 after 66 s | 503 after 2.9 s p50, 5.7 s max |
| Returns 503 | `gpt-6-luna` | 200 after 3.7 s p50, 5.1 s max | 200 after 1.8 s p50, 2.9 s max |
| Never answers | `gpt-6-luna` | 200 after 67 s p50, 68 s max | 200 after 5.1 s p50, 8.6 s max |

Utility calls never switch models. When the primary is unavailable for reranking, retrieval keeps the original order and reports a degraded stage. Fallback for answers is disabled by default and can start only before the first stream event. 31 seconds after the provider returned, all questions succeeded again.

## Real model

12 questions to MiniMax-M3.1-Flash at medium effort, two at a time, over ten fictional documents with keyword search.

| | p50, s | p95, s | Max, s |
|---|---:|---:|---:|
| First token | 2.36 | 4.02 | 4.47 |
| Reranking | 1.14 | 1.82 | 1.85 |
| Generation | 1.22 | 2.59 | 2.88 |
| Full answer | 2.57 | 4.30 | 4.69 |

The run cost $0.0028 at list prices. With 12 questions the p95 is a rough estimate. The real model was faster here than the stub, mainly in reranking over this small corpus, so the stub figures are on the cautious side.

## Conditions

- 2027-01-02, Intel Core Ultra 9 275HX, Windows 11 with Docker Desktop, 24 logical CPUs and 15.3 GiB of memory for containers. The load generator ran on the same machine.
- One API process, one Celery worker with two processes, PostgreSQL 18 with 128 MiB of shared buffers, Redis 8 and SeaweedFS, as in `docker-compose.yml`. The API database held 30 documents before scenario 2.
- The stub answers like the provider. The time to the first token is log-normal with a median of 1.5 s and a p95 of 2.95 s, taken from the [evaluation of medium effort](../../benchmarks/README.md). A query embedding takes 0.15 s in the median, which is an assumption because no embedding key was available.
- Request limits were raised for the test. The budget check, usage records and locks stayed on.
- Search used 100,100 passages from shards [0136 and 0137](https://huggingface.co/datasets/CohereLabs/wikipedia-2023-11-embed-multilingual-v3/tree/ade45fb52bd549f5e8c065636fe4160a43c2af36/ru) of the Cohere Russian Wikipedia set, grouped into one document per article. The passages average about 350 characters, shorter than default chunks.
- Single runs. Not covered: several API processes, a network between the services, answers over a large corpus through the whole stack.

## Reproduce

The stack runs as the separate Compose project `knowledgehub-load` with its own ports and volumes. It does not read `.env`, so no real key is used.

```bash
uv run python -m benchmarks.load.run up prepare ask bulk cache outage account-limit
uv run python -m benchmarks.load.run down  # Removes only this project and its volumes
uv run python -m benchmarks.load.real_model  # Billed: about 25 calls to the configured model
```

For scenario 3 save the vectors and passages outside the repository. Both files must have the same order.

```bash
BASE=https://huggingface.co/datasets/CohereLabs/wikipedia-2023-11-embed-multilingual-v3/resolve/ade45fb52bd549f5e8c065636fe4160a43c2af36/ru
curl -fL $BASE/0137.parquet -o ../ru-0137.parquet
curl -fL $BASE/0136.parquet -o ../ru-0136.parquet
uv run --with duckdb python - <<'PY'
import duckdb, json, numpy as np
rows = [
    row
    for name in ("0137", "0136")
    for row in duckdb.read_parquet(f"../ru-{name}.parquet").select("title, text, emb").fetchall()
][:100_100]
np.save("../ru100.npy", np.array([emb for _, _, emb in rows], dtype=np.float32))
with open("../ru100.jsonl", "w", encoding="utf-8") as file:
    file.writelines(json.dumps([title, text], ensure_ascii=False) + "\n" for title, text, _ in rows)
PY
uv run python -m benchmarks.load.retrieval ../ru100.npy ../ru100.jsonl
uv run python -m benchmarks.vector_index ../ru100.npy --sizes 100000
```
