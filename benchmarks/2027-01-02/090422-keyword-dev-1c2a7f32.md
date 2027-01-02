# MiniMax-M3.1-Flash · high effort · keyword-dev

Started 2027-01-02 09:04:22 UTC · completed

Run `1c2a7f32-3d27-451b-aded-6a8375ef6195` · development split · 1 repetition(s) per variant

Judge · MiniMax-M3.1-Flash (high effort)

Search modes · keyword

60 rows. USD 0.0196280100 metered, 0.0000000000 reserved.

Dataset `v1` · `bd7034171f3385743dfe41be6b5b279c5317044d4976a02b86bb4c0b443a3882`

Commit `25e2d8e0d2f4db14409567ba6613748d476a9050` · source `5e2204392ea6a4c9a694230c44d6c460c9dc5f7bd735920093b091d539c8bbdd`

<details><summary>Provider and retrieval settings</summary>

```json
{
  "providers": {
    "embedding_batch_tokens": 32000,
    "embedding_model": "fake-shake256",
    "embedding_timeout_seconds": 20.0,
    "embedding_usd_per_million": "0",
    "endpoint_sha256": "7c905531d1ea5ee19e1ee31ff53ca2fe8e7c42e671ca5dd2d9d7573ba618e256",
    "llm_answer_effort": "high",
    "llm_answer_model": "MiniMax-M3.1-Flash",
    "llm_timeout_seconds": 60.0,
    "llm_utility_effort": "high",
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
| keyword | all | 60 | 0.8794 | 0.2128 | 0.9149 | 0.8806 | 0.9348 | 0.8696 | 0.9457 | 0.9500 | 0.0426 | 0.0769 | 1664.4 | 1824.0 | 0.0001612 | 0.0001659 |
| keyword | ambiguous | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 0.8333 | 1.0000 | 1.0000 | 0.0000 | — | 1921.1 | 2048.5 | 0.0001762 | 0.0001974 |
| keyword | factual | 18 | 0.8889 | 0.1778 | 0.8611 | 0.8684 | 0.9412 | 0.9412 | 0.9412 | 0.9444 | 0.0556 | — | 1521.7 | 1610.9 | 0.0001149 | 0.0001438 |
| keyword | multi_document | 12 | 0.6944 | 0.2833 | 0.8750 | 0.7299 | 0.8182 | 0.6364 | 0.8636 | 0.9167 | 0.0833 | — | 1802.9 | 2041.2 | 0.0002273 | 0.0003000 |
| keyword | prompt_injection | 6 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 0.0000 | 2072.2 | 2130.3 | 0.0001772 | 0.0000642 |
| keyword | technical | 9 | 1.0000 | 0.2000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | — | 1680.1 | 1935.1 | 0.0001630 | 0.0002003 |
| keyword | unanswerable | 9 | — | — | — | — | 1.0000 | 1.0000 | 1.0000 | 0.8889 | — | 0.1111 | 1306.5 | 1495.9 | 0.0001434 | 0.0000440 |

## Coverage and latency

- keyword · ttft_ms p95 3252.5, latency_ms p95 3785.0 · degraded 0 · judged 46 · judge errors 0

## Question bootstrap, 95% intervals

| Variant | Metric | n | Mean [95% CI] | Paired n | Difference vs keyword [95% CI] | Includes zero |
|---|---|---:|---|---:|---|---|
| keyword | recall5 | 47 | 0.8794 [0.7908, 0.9539] | 0 | — | — |
| keyword | precision5 | 47 | 0.2128 [0.1872, 0.2383] | 0 | — | — |
| keyword | mrr | 47 | 0.9149 [0.8298, 0.9787] | 0 | — | — |
| keyword | ndcg5 | 47 | 0.8806 [0.7976, 0.9506] | 0 | — | — |
| keyword | faithfulness | 46 | 0.9348 [0.8478, 1.0000] | 0 | — | — |
| keyword | relevance | 46 | 0.8696 [0.7609, 0.9565] | 0 | — | — |
| keyword | citation_accuracy | 46 | 0.9457 [0.8804, 1.0000] | 0 | — | — |
| keyword | abstention | 60 | 0.9500 [0.8833, 1.0000] | 0 | — | — |
| keyword | false_refusal | 47 | 0.0426 [0.0000, 0.1064] | 0 | — | — |
| keyword | false_answer | 13 | 0.0769 [0.0000, 0.2308] | 0 | — | — |
| keyword | ttft_ms | 60 | 1664.4 [1464.8, 1884.2] | 0 | — | — |
| keyword | latency_ms | 60 | 1824.0 [1614.0, 2048.7] | 0 | — | — |
| keyword | cost_usd | 60 | 0.0001612 [0.0001440, 0.0001774] | 0 | — | — |
| keyword | judge_usd | 60 | 0.0001659 [0.0001295, 0.0002037] | 0 | — | — |

## Paired changes from MiniMax-M3.1-Flash (low effort)

Current minus baseline `4405cced-c530-4423-9be3-b6553986b9a0`. Average repetitions within question first.

| Variant | Metric | Paired n | Change | 95% CI | Includes zero |
|---|---|---:|---:|---|---|
| keyword | recall5 | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | precision5 | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | mrr | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | ndcg5 | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | faithfulness | 46 | 0.0000 | [-0.0652, 0.0652] | yes |
| keyword | relevance | 46 | 0.0000 | [-0.0652, 0.0652] | yes |
| keyword | citation_accuracy | 46 | -0.0109 | [-0.0761, 0.0543] | yes |
| keyword | abstention | 60 | 0.0167 | [0.0000, 0.0500] | yes |
| keyword | false_refusal | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | false_answer | 13 | -0.0769 | [-0.2308, 0.0000] | yes |
| keyword | ttft_ms | 60 | 409.0 | [222.8, 612.2] | no |
| keyword | latency_ms | 60 | 405.0 | [222.5, 611.5] | no |
| keyword | cost_usd | 60 | 0.0000271 | [0.0000179, 0.0000373] | no |
| keyword | judge_usd | 60 | 0.0000268 | [0.0000043, 0.0000490] | no |

## Paired changes from MiniMax-M3.1-Flash (medium effort)

Current minus baseline `c5047d70-491f-44d2-a84a-e8d62d2d534a`. Average repetitions within question first.

| Variant | Metric | Paired n | Change | 95% CI | Includes zero |
|---|---|---:|---:|---|---|
| keyword | recall5 | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | precision5 | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | mrr | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | ndcg5 | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | faithfulness | 45 | 0.0000 | [-0.0667, 0.0667] | yes |
| keyword | relevance | 45 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | citation_accuracy | 45 | 0.0111 | [-0.0556, 0.0778] | yes |
| keyword | abstention | 60 | 0.0000 | [-0.0500, 0.0500] | yes |
| keyword | false_refusal | 47 | 0.0000 | [0.0000, 0.0000] | yes |
| keyword | false_answer | 13 | 0.0000 | [-0.2308, 0.2308] | yes |
| keyword | ttft_ms | 60 | -11.5 | [-370.3, 293.3] | yes |
| keyword | latency_ms | 60 | -26.8 | [-394.5, 283.5] | yes |
| keyword | cost_usd | 60 | 0.0000032 | [-0.0000028, 0.0000095] | yes |
| keyword | judge_usd | 60 | 0.0000219 | [0.0000023, 0.0000441] | no |

[Replay configuration](090422-keyword-dev-1c2a7f32.json)
