# MiniMax-M3.1-Flash · low effort · keyword-dev

Started 2027-01-02 08:52:47 UTC · completed

Run `4405cced-c530-4423-9be3-b6553986b9a0` · development split · 1 repetition(s) per variant

Judge · MiniMax-M3.1-Flash (low effort)

Search modes · keyword

60 rows. USD 0.0163880850 metered, 0.0000000000 reserved.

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
| keyword | all | 60 | 0.8794 | 0.2128 | 0.9149 | 0.8806 | 0.9362 | 0.8723 | 0.9574 | 0.9333 | 0.0426 | 0.1538 | 1255.4 | 1419.1 | 0.0001341 | 0.0001391 |
| keyword | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 0.8333 | 1.0000 | 1.0000 | 0.0000 | — | 1146.3 | 1285.0 | 0.0001442 | 0.0001783 |
| keyword | factual | 18 | 0.8889 | 0.1778 | 0.8611 | 0.8684 | 1.0000 | 0.9412 | 1.0000 | 0.9444 | 0.0556 | — | 1018.4 | 1114.7 | 0.0001037 | 0.0001201 |
| keyword | multi_document | 12 | 0.6944 | 0.2833 | 0.8750 | 0.7299 | 0.8182 | 0.7273 | 0.9091 | 0.9167 | 0.0833 | — | 1415.8 | 1716.6 | 0.0001922 | 0.0002275 |
| keyword | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 0.0000 | 991.8 | 1022.8 | 0.0001086 | 0.0000598 |
| keyword | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 0.8889 | 1.0000 | 0.8889 | 1.0000 | 0.0000 | — | 1540.7 | 1788.2 | 0.0001359 | 0.0001637 |
| keyword | unanswerable | 9 | — | — | — | — | 1.0000 | 0.5000 | 1.0000 | 0.7778 | — | 0.2222 | 1478.6 | 1615.6 | 0.0001256 | 0.0000613 |

## Coverage and latency

- keyword · ttft_ms p95 2177.7, latency_ms p95 2290.0 · degraded 0 · judged 47 · judge errors 0

## Question bootstrap, 95% intervals

| Variant | Metric | n | Mean [95% CI] | Paired n | Difference vs keyword [95% CI] | Includes zero |
|---|---|---:|---|---:|---|---|
| keyword | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 0 | — | — |
| keyword | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 0 | — | — |
| keyword | mrr | 47 | 0.9149 [0.8298, 0.9787] | 0 | — | — |
| keyword | ndcg5 | 47 | 0.8806 [0.7976, 0.9506] | 0 | — | — |
| keyword | faithfulness | 47 | 0.9362 [0.8511, 1.0000] | 0 | — | — |
| keyword | relevance | 47 | 0.8723 [0.7660, 0.9574] | 0 | — | — |
| keyword | citation_accuracy | 47 | 0.9574 [0.8936, 1.0000] | 0 | — | — |
| keyword | abstention | 60 | 0.9333 [0.8667, 0.9833] | 0 | — | — |
| keyword | false_refusal | 47 | 0.0426 [0.0000, 0.1064] | 0 | — | — |
| keyword | false_answer | 13 | 0.1538 [0.0000, 0.3846] | 0 | — | — |
| keyword | ttft_ms | 60 | 1255.4 [1124.5, 1394.8] | 0 | — | — |
| keyword | latency_ms | 60 | 1419.1 [1276.0, 1566.2] | 0 | — | — |
| keyword | cost_usd | 60 | 0.0001341 [0.0001180, 0.0001490] | 0 | — | — |
| keyword | judge_usd | 60 | 0.0001391 [0.0001124, 0.0001653] | 0 | — | — |

[Replay configuration](085247-keyword-dev-4405cced.json)
