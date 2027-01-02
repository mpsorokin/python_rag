# Search configurations

**Status.** Live configurations A to D still require an embedding API key. The [offline A–D check](../evaluation-report.md#verification-on-the-current-code) verifies execution only. The results below cover reranking and rewriting on top of keyword search only. They do not show whether hybrid search is better than vector search.

**Decision so far.** Keep reranking on. Keep query rewriting off by default: it finds more, but adds about 1.6 s before the answer starts and hits its time limit most often. Review both after measuring A to D.

## Results

Two runs of each configuration on 2027-01-02. Reranking and rewriting use `MiniMax-M3.1-Flash` with `effort: low`. Two values show both runs. The first row was measured again after the order of equal scores became fixed. Before that, its recall varied between 0.72 and 0.76 from one indexing to the next. The other rows were measured before this change.

| Configuration | Recall@5 | MRR@20 | Latency p50, s | Latency p95, s | USD per 1,000 queries | Steps skipped |
|---|---:|---:|---:|---:|---:|---:|
| Keyword | 0.720 | 0.657 | 0.013 | 0.03 | 0 | 0 |
| Keyword + reranking | 0.800 | 0.800 | 0.80 / 0.66 | 2.4 / 2.3 | 0.065 / 0.027 | 0 / 0 |
| Keyword + rewriting | 0.960 | 0.898 / 0.919 | 1.59 / 1.68 | 3.5 / 3.6 | 0.086 / 0.076 | 1 / 2 |
| Keyword + both | 1.000 | 1.000 | 2.74 / 2.45 | 6.3 / 7.2 | 0.190 / 0.146 | 1 / 3 |

"Steps skipped" counts the queries out of 25 in which a step exceeded its time limit. All of them were rewriting. The search then used the original question. The historical costs exclude those interrupted calls. The current [generation service](../../app/rag/generation.py) can record estimated usage on timeout. The default utility effort has since changed to medium.

## What each step changes

- **Rewriting bridges languages.** Keyword search cannot match a Russian question to an English document. `m02`, `m06`, `m09`, `m15` and `m29` had no relevant result at all. With key terms in both languages each of them was found in first place.
- **Reranking fixes the order, not the candidates.** It moved the right chunk to first place from 8 in `m04` and from 6 in `m12`. It could not help the five questions above, because the chunk was not among the candidates.
- **Rewriting can do harm.** "Можно ли выложить обычное изменение в пятницу?" (`m08`) dropped from 4 to 7 or 8. The model replaced "выложить" with synonyms that the document does not use. Reranking brought the chunk back to first place.
- **Precise questions need neither step.** Questions with an exact name, such as `ORB-4012` or `ORBITA_MAX_CONNECTIONS`, were already first. Both steps only add latency there.

## Latency of hybrid search

These numbers cover the database only. The request to the embedding API comes on top and has not been measured.

| Chunks | Vector p95, ms | Keyword p95, ms | Hybrid p95, ms |
|---:|---:|---:|---:|
| 62 (mini dataset) | — | 27 | 24 |
| 20,000 (synthetic) | 11 | 375 | 411 |

The synthetic chunks are random words from the corpus with random vectors. Almost every chunk matches every question, which is close to the worst case for keyword search. Its cost grows with the number of matching chunks, because `ts_rank` reads each of them. The [later load test](performance.md) measured a hybrid p95 of 846–915 ms at 100,000 chunks.

## Limits

- 25 answerable questions over ten short documents. One question is 4 percentage points of recall.
- The rewriting prompt was adjusted on these same questions, so its result is optimistic. The held-out test set of the full evaluation has to confirm it.
- Eight requests ran at the same time at 30 requests per minute, the pace that an M Plan key sustains. At 60 per minute it rejected requests after about 80.
- `ts_rank` does not know how rare a word is in the corpus, unlike BM25. Fusion uses only its order.
- A language model as a reranker needs no extra provider, but is slower than a dedicated cross-encoder and its answers vary. A rerank API can be added behind the same `Reranker` protocol.

## Reproduce

Set `OPENAI_API_KEY`, or `VOYAGE_API_KEY` with `EMBEDDING_PROVIDER=voyage`, for the first command.

```bash
uv run python -m scripts.quick_eval --repeat 2   # A, B, C and D, about 6 minutes
EMBEDDING_PROVIDER=fake LLM_UTILITY_EFFORT=low uv run python -m scripts.quick_eval \
  keyword keyword+rerank keyword+rewrite keyword+both --repeat 2   # The table above, about 7 minutes
```

The script also prints the questions in which the right chunk is not first everywhere, with its rank in each configuration and the rewritten queries. The requests are billed or count against the plan quota.
