# Cost of answering 1,000 questions per day

## Measured baseline

The [medium-effort Beacon run](../benchmarks/2027-01-02/085554-keyword-dev-c5047d70.md) spent **$0.018125** on 60 dev questions including **$0.008645** for the judge, rounded. That leaves approximately $0.009480 for the questions, **$0.000158 per question**, $0.158 per 1,000, or $4.74 per 30,000 with the same mix. This includes refusals. Retrieval used PostgreSQL keywords, with no paid query embedding, rewriting or reranking. None of A–D uses that configuration.

## Planning scenario for A–D

No live embedding key was available for this comparison. The table is a **token budget scenario**, with deliberately fixed prompt sizes so the additional calls are visible. It does not predict the number of tokens the corpus will actually need. It uses the repository's [LLM catalogue](../app/providers/llm/models.toml), [embedding adapter](../app/providers/embeddings/providers.py) and [variant definitions](../app/modules/evaluations/config.py).

Assume one standalone question, a cold cache, enough results to run every enabled stage, no retries and no discounted reads. Use MiniMax-M3.1-Flash at medium effort, $0.15 input and $0.60 output per million tokens, including reasoning in output. Use text-embedding-3-small at $0.02 per million input tokens. Inputs include prompt framing. PostgreSQL adds no provider token charges.

| Call | Assumed input / output tokens | USD per call |
|---|---:|---:|
| Embed query | 32 / 0 | 0.00000064 |
| Answer | 4,000 / 500 | 0.00090000 |
| Rerank one list of candidates | 6,000 / 200 | 0.00102000 |
| Rewrite question | 400 / 100 | 0.00012000 |

| Variant | Enabled stages before generation | USD per question | USD per 1,000/day | USD per 30 days |
|---|---|---:|---:|---:|
| A | Vector | 0.00090064 | 0.90064 | 27.02 |
| B | Vector + keywords + RRF | 0.00090064 | 0.90064 | 27.02 |
| C | B + rerank | 0.00192064 | 1.92064 | 57.62 |
| D | Rewrite, then C | 0.00204064 | 2.04064 | 61.22 |

For example, C costs `(32 × 0.02 + 10,000 × 0.15 + 700 × 0.60) / 1,000,000` USD. B and A only tie because the assumed answer lengths and context sizes are identical. In practice, different retrieved passages affect both. In this scenario D costs an extra $1.14 per 1,000 questions over A. Reranking accounts for $1.02 of that difference. No paired live quality measurement yet justifies the premium.

At 1,000 requests per day in one workspace, C and D would both exceed the default **$50 monthly** cap despite fitting within **$5 daily**. These projections describe demand before enforcement. The [budget check](../app/modules/usage/budget.py) also accounts for reservations. Other workloads draw on the same budget. History can trigger rewriting in any configuration. A cache hit can avoid provider calls and empty context skips answer generation.

## Replacing assumptions with observations

1. Run the [paid development comparison](../README.md#evaluation) on an isolated workspace with the chosen providers. Use the same questions and settings across variants, then freeze the setup before the held-out comparison.
2. Compute the mean of `metrics.cost_usd` over all questions per variant, including zeros. In repeated runs average within question first. Multiply by 1,000 and 30,000 for the daily and monthly forecasts. Keep `judge_usd` and indexing separate. Report degraded stages and incomplete runs.
3. For application traffic use the workspace usage report by operation over an isolated interval. The answer's `usage` omits embedding, rewriting and ranking. [Generation](../app/rag/generation.py) estimates some interrupted calls. Individual attempts inside a retried provider operation can be missing. Compare against billing records before committing capacity.

Hosting, S3, storage, network, document ingestion, summaries and evaluation are excluded from the per-question scenario. Indexing one million input tokens once adds $0.02 with the configured OpenAI model or $0.06 with Voyage, before any discounts. Rebuilds can repeat that expense.
