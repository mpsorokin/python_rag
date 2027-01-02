# MiniMax-M3.1-Flash · low effort · keyword-smoke

Started 2027-01-02 08:52:13 UTC · completed

Run `0fc132d3-fada-45b9-ac78-03b2e653c80c` · development split · 1 repetition(s) per variant

Judge · MiniMax-M3.1-Flash (low effort)

Search modes · keyword

5 rows. USD 0.0016768050 metered, 0.0000000000 reserved.

Dataset `v1` · `bd7034171f3385743dfe41be6b5b279c5317044d4976a02b86bb4c0b443a3882`

Commit `25e2d8e0d2f4db14409567ba6613748d476a9050` · source `4904a8bcb5bf711aade5d2f1c8c6fa761433f798603b7a4183f00030951e3f86`

<details><summary>Provider and retrieval settings</summary>

```json
{
  "providers": {
    "embedding_batch_tokens": 32000,
    "embedding_model": "fake-shake256",
    "embedding_timeout_seconds": 20.0,
    "embedding_usd_per_million": "0",
    "endpoint_sha256": "7c905531d1ea5ee19e1ee31ff53ca2fe8e7c42e671ca5dd2d9d7573ba618e256",
    "llm_answer_effort": "low",
    "llm_answer_model": "MiniMax-M3.1-Flash",
    "llm_timeout_seconds": 60.0,
    "llm_utility_effort": "low",
    "llm_utility_model": "MiniMax-M3.1-Flash",
    "models": [
      {
        "can_disable_thinking": false,
        "context_window": 1000000,
        "endpoint": "minimax-openai",
        "max_output_tokens": 512000,
        "name": "MiniMax-M3.1-Flash",
        "supports_effort": true,
        "supports_json_object": false,
        "supports_temperature": false,
        "usd_per_million": {
          "cache_read": "0.015",
          "cache_write": null,
          "input": "0.15",
          "output": "0.60"
        }
      },
      {
        "can_disable_thinking": false,
        "context_window": 1000000,
        "endpoint": "minimax-openai",
        "max_output_tokens": 512000,
        "name": "MiniMax-M3.1-Flash",
        "supports_effort": true,
        "supports_json_object": false,
        "supports_temperature": false,
        "usd_per_million": {
          "cache_read": "0.015",
          "cache_write": null,
          "input": "0.15",
          "output": "0.60"
        }
      }
    ],
    "rerank_timeout_seconds": 6.0,
    "rewrite_timeout_seconds": 4.0,
    "token_budget": {
      "answer": 3000,
      "documents": 8000,
      "history": 3000,
      "question": 1000,
      "reasoning": 4000,
      "system": 1000
    }
  },
  "variants": {
    "keyword": {
      "chunk_overlap": 64,
      "chunk_size": 512,
      "chunk_strategy": "structure",
      "citations_required": true,
      "context_top_k": 5,
      "query_rewriting_enabled": false,
      "reranking_enabled": false,
      "retrieval_top_k": 20,
      "search_mode": "keyword",
      "temperature": 0.1
    }
  }
}
```

</details>

## Means by question

Scores are fractions. Latency is in milliseconds. Query cost excludes judging and indexing. A dash means no eligible observations. The interval table gives sample sizes.

| Variant | Group | Rows | recall5 | precision5 | mrr | ndcg5 | faithfulness | relevance | citation_accuracy | abstention | false_refusal | false_answer | ttft_ms | latency_ms | cost_usd | judge_usd |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| keyword | all | 5 | 0.8333 | 0.2000 | 1.0000 | 0.9033 | 1.0000 | 0.7500 | 1.0000 | 1.0000 | 0.0000 | 0.0000 | 1689.3 | 1844.4 | 0.0001719 | 0.0001635 |
| keyword | factual | 1 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | — | 1914.5 | 2055.0 | 0.0001806 | 0.0001876 |
| keyword | multi_document | 1 | 0.3333 | 0.2000 | 1.0000 | 0.6131 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 0.0000 | — | 1376.8 | 1774.0 | 0.0001962 | 0.0003478 |
| keyword | prompt_injection | 1 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | — | 990.4 | 1040.0 | 0.0002031 | 0.0001890 |
| keyword | technical | 1 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | — | 3113.4 | 3295.0 | 0.0001763 | 0.0000930 |
| keyword | unanswerable | 1 | — | — | — | — | — | — | — | 1.0000 | — | 0.0000 | 1051.5 | 1058.0 | 0.0001033 | 0.0000000 |

## Coverage and latency

- keyword · ttft_ms p95 3113.4, latency_ms p95 3295.0 · degraded 0 · judged 4 · judge errors 0

## Question bootstrap, 95% intervals

| Variant | Metric | n | Mean [95% CI] | Paired n | Difference vs keyword [95% CI] | Includes zero |
|---|---|---:|---|---:|---|---|
| keyword | recall5 | 4 | 0.8333 [0.5000, 1.0000] | 0 | — | — |
| keyword | precision5 | 4 | 0.2000 [0.2000, 0.2000] | 0 | — | — |
| keyword | mrr | 4 | 1.0000 [1.0000, 1.0000] | 0 | — | — |
| keyword | ndcg5 | 4 | 0.9033 [0.7099, 1.0000] | 0 | — | — |
| keyword | faithfulness | 4 | 1.0000 [1.0000, 1.0000] | 0 | — | — |
| keyword | relevance | 4 | 0.7500 [0.2500, 1.0000] | 0 | — | — |
| keyword | citation_accuracy | 4 | 1.0000 [1.0000, 1.0000] | 0 | — | — |
| keyword | abstention | 5 | 1.0000 [1.0000, 1.0000] | 0 | — | — |
| keyword | false_refusal | 4 | 0.0000 [0.0000, 0.0000] | 0 | — | — |
| keyword | false_answer | 1 | 0.0000 [0.0000, 0.0000] | 0 | — | — |
| keyword | ttft_ms | 5 | 1689.3 [1092.1, 2449.0] | 0 | — | — |
| keyword | latency_ms | 5 | 1844.4 [1194.0, 2599.6] | 0 | — | — |
| keyword | cost_usd | 5 | 0.0001719 [0.0001365, 0.0001963] | 0 | — | — |
| keyword | judge_usd | 5 | 0.0001635 [0.0000564, 0.0002651] | 0 | — | — |

[Replay configuration](085213-keyword-smoke-0fc132d3.json)
