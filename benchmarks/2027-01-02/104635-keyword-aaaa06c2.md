# Retrieval only · keyword

Started 2027-01-02 10:46:35 UTC · completed

Run `aaaa06c2-51d3-4c62-9058-4451e96723fc` · development split · 1 repetition(s) per variant

No answer or judge model was invoked.

Search modes · keyword

540 rows. USD 0.0000000000 metered, 0.0000000000 reserved.

Dataset `v1` · `bd7034171f3385743dfe41be6b5b279c5317044d4976a02b86bb4c0b443a3882`

Commit `4274eb33b40320385473d96b2a5165ebc65268b9` · source `839719b5a456fc1b677f36f5e084c778ebdd658c3e68176d2f209369b5be1ace`

<details><summary>Provider and retrieval settings</summary>

```json
{
  "providers": {
    "embedding_model": "fake-shake256",
    "embedding_usd_per_million": "0"
  },
  "variants": {
    "fixed": {
      "budget_action": "reject",
      "chunk_overlap": 64,
      "chunk_size": 512,
      "chunk_strategy": "fixed",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "overlap0": {
      "budget_action": "reject",
      "chunk_overlap": 0,
      "chunk_size": 512,
      "chunk_strategy": "sliding",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "overlap128": {
      "budget_action": "reject",
      "chunk_overlap": 128,
      "chunk_size": 512,
      "chunk_strategy": "sliding",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "reference": {
      "budget_action": "reject",
      "chunk_overlap": 64,
      "chunk_size": 512,
      "chunk_strategy": "sliding",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "size1024": {
      "budget_action": "reject",
      "chunk_overlap": 64,
      "chunk_size": 1024,
      "chunk_strategy": "sliding",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "size256": {
      "budget_action": "reject",
      "chunk_overlap": 64,
      "chunk_size": 256,
      "chunk_strategy": "sliding",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "structure": {
      "budget_action": "reject",
      "chunk_overlap": 64,
      "chunk_size": 512,
      "chunk_strategy": "structure",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "top10": {
      "budget_action": "reject",
      "chunk_overlap": 64,
      "chunk_size": 512,
      "chunk_strategy": "sliding",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 10,
      "search_mode": "keyword",
      "temperature": 0.1
    },
    "top5": {
      "budget_action": "reject",
      "chunk_overlap": 64,
      "chunk_size": 512,
      "chunk_strategy": "sliding",
      "citations_required": true,
      "context_top_k": 5,
      "daily_budget_usd": null,
      "monthly_budget_usd": null,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 5,
      "search_mode": "keyword",
      "temperature": 0.1
    }
  }
}
```

</details>

## Means by question

Scores are fractions. Latency is in milliseconds. Query cost excludes judging and indexing. A dash means no eligible observations. The interval table gives sample sizes.

| Variant | Group | Rows | recall5 | precision5 | mrr | ndcg5 | latency_ms | cost_usd | judge_usd |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| reference | all | 60 | 0.8794 | 0.2128 | 0.9220 | 0.8885 | 8.3 | 0.0000000 | 0.0000000 |
| reference | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 8.1 | 0.0000000 | 0.0000000 |
| reference | factual | 18 | 0.8889 | 0.1778 | 0.8889 | 0.8889 | 8.9 | 0.0000000 | 0.0000000 |
| reference | multi_document | 12 | 0.6944 | 0.2833 | 0.8611 | 0.7299 | 8.2 | 0.0000000 | 0.0000000 |
| reference | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 7.8 | 0.0000000 | 0.0000000 |
| reference | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 8.0 | 0.0000000 | 0.0000000 |
| reference | unanswerable | 9 | — | — | — | — | 7.8 | 0.0000000 | 0.0000000 |
| fixed | all | 60 | 0.8794 | 0.2128 | 0.9220 | 0.8885 | 8.9 | 0.0000000 | 0.0000000 |
| fixed | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 8.0 | 0.0000000 | 0.0000000 |
| fixed | factual | 18 | 0.8889 | 0.1778 | 0.8889 | 0.8889 | 8.9 | 0.0000000 | 0.0000000 |
| fixed | multi_document | 12 | 0.6944 | 0.2833 | 0.8611 | 0.7299 | 8.6 | 0.0000000 | 0.0000000 |
| fixed | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 7.8 | 0.0000000 | 0.0000000 |
| fixed | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.0 | 0.0000000 | 0.0000000 |
| fixed | unanswerable | 9 | — | — | — | — | 10.8 | 0.0000000 | 0.0000000 |
| overlap0 | all | 60 | 0.8794 | 0.2128 | 0.9220 | 0.8885 | 9.9 | 0.0000000 | 0.0000000 |
| overlap0 | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.2 | 0.0000000 | 0.0000000 |
| overlap0 | factual | 18 | 0.8889 | 0.1778 | 0.8889 | 0.8889 | 9.4 | 0.0000000 | 0.0000000 |
| overlap0 | multi_document | 12 | 0.6944 | 0.2833 | 0.8611 | 0.7299 | 9.9 | 0.0000000 | 0.0000000 |
| overlap0 | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.6 | 0.0000000 | 0.0000000 |
| overlap0 | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 10.2 | 0.0000000 | 0.0000000 |
| overlap0 | unanswerable | 9 | — | — | — | — | 11.5 | 0.0000000 | 0.0000000 |
| overlap128 | all | 60 | 0.8794 | 0.2170 | 0.9220 | 0.8885 | 9.8 | 0.0000000 | 0.0000000 |
| overlap128 | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.9 | 0.0000000 | 0.0000000 |
| overlap128 | factual | 18 | 0.8889 | 0.1778 | 0.8889 | 0.8889 | 9.3 | 0.0000000 | 0.0000000 |
| overlap128 | multi_document | 12 | 0.6944 | 0.2833 | 0.8611 | 0.7299 | 9.6 | 0.0000000 | 0.0000000 |
| overlap128 | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 10.0 | 0.0000000 | 0.0000000 |
| overlap128 | technical | 9 | 1.0000 | 0.2222 | 1.0000 | 1.0000 | 10.5 | 0.0000000 | 0.0000000 |
| overlap128 | unanswerable | 9 | — | — | — | — | 9.9 | 0.0000000 | 0.0000000 |
| size1024 | all | 60 | 0.8794 | 0.2170 | 0.9255 | 0.8902 | 9.8 | 0.0000000 | 0.0000000 |
| size1024 | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.2 | 0.0000000 | 0.0000000 |
| size1024 | factual | 18 | 0.8889 | 0.1778 | 0.8889 | 0.8889 | 9.3 | 0.0000000 | 0.0000000 |
| size1024 | multi_document | 12 | 0.6944 | 0.3000 | 0.8750 | 0.7366 | 11.3 | 0.0000000 | 0.0000000 |
| size1024 | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.1 | 0.0000000 | 0.0000000 |
| size1024 | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 10.2 | 0.0000000 | 0.0000000 |
| size1024 | unanswerable | 9 | — | — | — | — | 9.5 | 0.0000000 | 0.0000000 |
| size256 | all | 60 | 0.8794 | 0.2383 | 0.8936 | 0.8622 | 9.0 | 0.0000000 | 0.0000000 |
| size256 | ambiguous | 6 | 1.0000 | 0.2333 | 0.8333 | 0.8770 | 7.9 | 0.0000000 | 0.0000000 |
| size256 | factual | 18 | 0.8889 | 0.1889 | 0.8611 | 0.8684 | 9.4 | 0.0000000 | 0.0000000 |
| size256 | multi_document | 12 | 0.6944 | 0.3167 | 0.8750 | 0.7190 | 9.2 | 0.0000000 | 0.0000000 |
| size256 | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 8.3 | 0.0000000 | 0.0000000 |
| size256 | technical | 9 | 1.0000 | 0.2444 | 1.0000 | 1.0000 | 8.7 | 0.0000000 | 0.0000000 |
| size256 | unanswerable | 9 | — | — | — | — | 9.5 | 0.0000000 | 0.0000000 |
| structure | all | 60 | 0.8794 | 0.2128 | 0.9149 | 0.8806 | 8.4 | 0.0000000 | 0.0000000 |
| structure | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 8.0 | 0.0000000 | 0.0000000 |
| structure | factual | 18 | 0.8889 | 0.1778 | 0.8611 | 0.8684 | 9.3 | 0.0000000 | 0.0000000 |
| structure | multi_document | 12 | 0.6944 | 0.2833 | 0.8750 | 0.7299 | 8.3 | 0.0000000 | 0.0000000 |
| structure | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 7.9 | 0.0000000 | 0.0000000 |
| structure | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 8.2 | 0.0000000 | 0.0000000 |
| structure | unanswerable | 9 | — | — | — | — | 7.7 | 0.0000000 | 0.0000000 |
| top10 | all | 60 | 0.8794 | 0.2128 | 0.9220 | 0.8885 | 8.2 | 0.0000000 | 0.0000000 |
| top10 | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 7.7 | 0.0000000 | 0.0000000 |
| top10 | factual | 18 | 0.8889 | 0.1778 | 0.8889 | 0.8889 | 8.3 | 0.0000000 | 0.0000000 |
| top10 | multi_document | 12 | 0.6944 | 0.2833 | 0.8611 | 0.7299 | 8.8 | 0.0000000 | 0.0000000 |
| top10 | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 8.8 | 0.0000000 | 0.0000000 |
| top10 | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 7.9 | 0.0000000 | 0.0000000 |
| top10 | unanswerable | 9 | — | — | — | — | 7.8 | 0.0000000 | 0.0000000 |
| top5 | all | 60 | 0.8794 | 0.2128 | 0.9220 | 0.8885 | 8.8 | 0.0000000 | 0.0000000 |
| top5 | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.1 | 0.0000000 | 0.0000000 |
| top5 | factual | 18 | 0.8889 | 0.1778 | 0.8889 | 0.8889 | 7.9 | 0.0000000 | 0.0000000 |
| top5 | multi_document | 12 | 0.6944 | 0.2833 | 0.8611 | 0.7299 | 8.7 | 0.0000000 | 0.0000000 |
| top5 | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 10.4 | 0.0000000 | 0.0000000 |
| top5 | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 9.6 | 0.0000000 | 0.0000000 |
| top5 | unanswerable | 9 | — | — | — | — | 8.7 | 0.0000000 | 0.0000000 |

## Coverage and latency

- reference · latency_ms p95 9.4 · degraded 0 · judged 0 · judge errors 0
- fixed · latency_ms p95 11.1 · degraded 0 · judged 0 · judge errors 0
- overlap0 · latency_ms p95 12.0 · degraded 0 · judged 0 · judge errors 0
- overlap128 · latency_ms p95 11.9 · degraded 0 · judged 0 · judge errors 0
- size1024 · latency_ms p95 12.2 · degraded 0 · judged 0 · judge errors 0
- size256 · latency_ms p95 10.4 · degraded 0 · judged 0 · judge errors 0
- structure · latency_ms p95 10.4 · degraded 0 · judged 0 · judge errors 0
- top10 · latency_ms p95 9.5 · degraded 0 · judged 0 · judge errors 0
- top5 · latency_ms p95 10.7 · degraded 0 · judged 0 · judge errors 0

## Question bootstrap, 95% intervals

| Variant | Metric | n | Mean [95% CI] | Paired n | Difference vs reference [95% CI] | Includes zero |
|---|---|---:|---|---:|---|---|
| reference | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 0 | — | — |
| reference | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 0 | — | — |
| reference | mrr | 47 | 0.9220 [0.8369, 0.9858] | 0 | — | — |
| reference | ndcg5 | 47 | 0.8885 [0.8034, 0.9588] | 0 | — | — |
| reference | latency_ms | 60 | 8.3 [8.0, 8.6] | 0 | — | — |
| reference | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 0 | — | — |
| reference | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 0 | — | — |
| fixed | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| fixed | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| fixed | mrr | 47 | 0.9220 [0.8369, 0.9858] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| fixed | ndcg5 | 47 | 0.8885 [0.8034, 0.9588] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| fixed | latency_ms | 60 | 8.9 [8.6, 9.3] | 60 | 0.7 [0.3, 1.1] | no |
| fixed | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| fixed | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| overlap0 | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| overlap0 | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| overlap0 | mrr | 47 | 0.9220 [0.8369, 0.9858] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| overlap0 | ndcg5 | 47 | 0.8885 [0.8034, 0.9588] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| overlap0 | latency_ms | 60 | 9.9 [9.6, 10.2] | 60 | 1.7 [1.3, 2.1] | no |
| overlap0 | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| overlap0 | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| overlap128 | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| overlap128 | precision5 | 47 | 0.2170 [0.1915, 0.2426] | 47 | 0.0043 [0.0000, 0.0128] | yes |
| overlap128 | mrr | 47 | 0.9220 [0.8369, 0.9858] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| overlap128 | ndcg5 | 47 | 0.8885 [0.8034, 0.9588] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| overlap128 | latency_ms | 60 | 9.8 [9.5, 10.0] | 60 | 1.5 [1.1, 1.8] | no |
| overlap128 | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| overlap128 | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| size1024 | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| size1024 | precision5 | 47 | 0.2170 [0.1872, 0.2468] | 47 | 0.0043 [0.0000, 0.0128] | yes |
| size1024 | mrr | 47 | 0.9255 [0.8404, 0.9894] | 47 | 0.0035 [0.0000, 0.0106] | yes |
| size1024 | ndcg5 | 47 | 0.8902 [0.8051, 0.9588] | 47 | 0.0017 [0.0000, 0.0051] | yes |
| size1024 | latency_ms | 60 | 9.8 [9.5, 10.2] | 60 | 1.6 [1.1, 2.0] | no |
| size1024 | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| size1024 | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| size256 | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| size256 | precision5 | 47 | 0.2383 [0.2043, 0.2723] | 47 | 0.0255 [0.0085, 0.0468] | no |
| size256 | mrr | 47 | 0.8936 [0.8085, 0.9574] | 47 | -0.0284 [-0.0638, 0.0035] | yes |
| size256 | ndcg5 | 47 | 0.8622 [0.7782, 0.9319] | 47 | -0.0263 [-0.0550, -0.0023] | no |
| size256 | latency_ms | 60 | 9.0 [8.8, 9.2] | 60 | 0.7 [0.4, 1.0] | no |
| size256 | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| size256 | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| structure | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| structure | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| structure | mrr | 47 | 0.9149 [0.8298, 0.9787] | 47 | -0.0071 [-0.0319, 0.0106] | yes |
| structure | ndcg5 | 47 | 0.8806 [0.7976, 0.9506] | 47 | -0.0079 [-0.0253, 0.0034] | yes |
| structure | latency_ms | 60 | 8.4 [8.2, 8.7] | 60 | 0.2 [-0.2, 0.4] | yes |
| structure | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| structure | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| top10 | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top10 | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top10 | mrr | 47 | 0.9220 [0.8369, 0.9858] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top10 | ndcg5 | 47 | 0.8885 [0.8034, 0.9588] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top10 | latency_ms | 60 | 8.2 [8.1, 8.4] | 60 | -0.0 [-0.3, 0.2] | yes |
| top10 | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| top10 | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| top5 | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top5 | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top5 | mrr | 47 | 0.9220 [0.8369, 0.9858] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top5 | ndcg5 | 47 | 0.8885 [0.8034, 0.9588] | 47 | 0.0000 [0.0000, 0.0000] | yes |
| top5 | latency_ms | 60 | 8.8 [8.5, 9.1] | 60 | 0.5 [0.1, 0.9] | no |
| top5 | cost_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |
| top5 | judge_usd | 60 | 0.0000000 [0.0000000, 0.0000000] | 60 | 0.0000000 [0.0000000, 0.0000000] | yes |

[Replay configuration](104635-keyword-aaaa06c2.json)
