# Benchmark history

**Current setting** · MiniMax-M3.1-Flash with medium reasoning effort for answers and utility calls. On January 2, high effort showed no clear quality gain over medium and exceeded the 3-second p95 target for the first visible token. Low effort had the lowest cost and latency.

## 2027-01-02 · Beacon v1

The six reports below use the same ten fictional documents. Times are UTC. Each report includes provider and retrieval settings, category means, eligible question counts, uncertainty intervals, a source fingerprint and a JSON configuration. The 40 held-out questions remain unused.

| Start | Run | Model and effort | Work | Result | Metered USD |
|---|---|---|---|---|---:|
| 08:52:13 | [Smoke test](2027-01-02/085213-keyword-smoke-0fc132d3.md) | MiniMax-M3.1-Flash, low | 5 questions, 4 judged | 3 of 4 answers relevant, one correct refusal | 0.001677 |
| 08:52:47 | [Development baseline](2027-01-02/085247-keyword-dev-4405cced.md) | MiniMax-M3.1-Flash, low | 60 questions, 47 judged | 56 correct answer-or-refuse decisions | 0.016388 |
| 08:55:35 | [Retrieval sweep](2027-01-02/085535-keyword-98233573.md) | PostgreSQL full-text search only | 9 variants × 60 questions | 87.94% Recall@5 in each variant | 0 |
| 08:55:54 | [Development comparison](2027-01-02/085554-keyword-dev-c5047d70.md) | MiniMax-M3.1-Flash, medium | 60 questions, 46 judged | 57 correct answer-or-refuse decisions | 0.018125 |
| 09:04:22 | [Comparison with low and medium](2027-01-02/090422-keyword-dev-1c2a7f32.md) | MiniMax-M3.1-Flash, high | 60 questions, 46 judged | 57 correct answer-or-refuse decisions | 0.019628 |
| 10:46:35 | [Retrieval verification](2027-01-02/104635-keyword-aaaa06c2.md) | PostgreSQL full-text search only | 9 variants × 60 questions | All 540 rows matched the earlier sweep on Recall@5, Precision@5, MRR and nDCG@5 | 0 |

### Does additional reasoning help?

All three development runs used structure-aware chunks with a 512-token limit, overlap of 64 for oversized blocks, 20 candidates and at most five context sources. We verified identical ranked hits and generation contexts for each question. Answer and judge effort changed together. Rewriting and reranking were off.

| Metric | Low | Medium | High | Measurement basis |
|---|---:|---:|---:|---|
| Faithfulness | 93.62% | 93.48% | 93.48% | Judge verdict on substantive answers |
| Answer relevance | 87.23% | 86.96% | 86.96% | Judge verdict on substantive answers |
| Citation accuracy | 95.74% | 93.48% | 94.57% | Mean supported fraction per answer |
| Abstention accuracy | 93.33% | 95.00% | 95.00% | All 60 questions |
| False refusals | 2/47 | 2/47 | 2/47 | Answerable questions |
| False answers | 2/13 | 1/13 | 1/13 | Questions requiring refusal |
| First visible token, p95 | 2.178 s | 2.948 s | 3.252 s | Includes retrieval |
| First token over 3 s | 1/60 | 3/60 | 4/60 | All questions |
| Verified answer, mean | 1.419 s | 1.851 s | 1.824 s | Excludes judge |
| Verified answer, p95 | 2.290 s | 3.122 s | 3.785 s | Excludes judge |
| Mean query cost per 1,000, USD | 0.1341 | 0.1580 | 0.1612 | Excludes judge |
| Judge cost for the run, USD | 0.008345 | 0.008645 | 0.009956 | Sum of metered judge usage |

**High versus medium.** All three modes answered the same 45 answerable questions. On these, both high and medium scored 42/45 for faithfulness and 39/45 for relevance. High gained 1.11 percentage points in citation accuracy on this matched set, with a 95% interval of −5.56 to +7.78 points. Mean latency fell by 27 ms [−395, +284] and mean query cost rose by 2.0%. Both intervals included zero. The p95 was higher at high effort. A single 10.208-second response at medium effort raised its mean.

**High versus low.** High took 405 ms longer on average [223, 612] and cost 20.3% more per query. Medium took 432 ms longer [187, 780] and cost 17.9% more than low. All paired quality intervals included zero. The [high-effort report](2027-01-02/090422-keyword-dev-1c2a7f32.md) gives both comparisons with 5,000 paired bootstrap resamples.

**Different refusals, same total.** High correctly declined to name the satellite carrier (q056). Low and medium described backup routing instead. On the tape restore price (q063), high explicitly said the price was missing but also gave the restore duration. The pipeline classified this as an answer. Medium returned a refusal. Abstention accuracy uses the final pipeline status, so it counts the high response as a false answer.

These are single passes at temperature 1, with no independent human calibration yet. See the [evaluation report](../docs/evaluation-report.md) for the failure analysis and test protocol. Model costs use returned token usage at configured list prices. Subscription credits and cash charges may differ.

## Earlier measurements

| Date | Model or method | Dataset and result | Details |
|---|---|---|---|
| 2027-01-02 | MiniMax-M3.1-Flash, low | Mini retrieval, 25 answerable questions. Keyword Recall@5 was .720. Adding reranking gave .800, rewriting .960 and both 1.000 in two passes | [Retrieval](../docs/benchmarks/retrieval.md) |
| 2027-01-01 | MiniMax-M4, low | 20/20 correct, median TTFT 0.95 s, USD 0.500 per 1,000 answers | [Answer comparison](../docs/benchmarks/answer-models.md) |
| 2027-01-01 | MiniMax-M3.1-Flash, low | 20/20 correct, median TTFT 1.25 s, USD 0.086 per 1,000 answers | [Answer comparison](../docs/benchmarks/answer-models.md) |
| 2027-01-01 | DeepSeek-Flash, reasoning off | 20/20 correct, median TTFT 1.08 s, USD 0.109 per 1,000 answers | [Answer comparison](../docs/benchmarks/answer-models.md) |
| 2027-01-01 | MiniMax-M3, reasoning off | 20/20 correct, median TTFT 0.50 s, USD 0.154 per 1,000 answers | [Answer comparison](../docs/benchmarks/answer-models.md) |
| 2027-01-01 | pgvector HNSW, precomputed Cohere multilingual vectors | 10,000 rows, .997 Recall@10 against exact neighbors, p95 2.45 ms | [Index comparison](../docs/benchmarks/vector-index.md) |

The January 1 answer benchmark supplied the evidence directly and checked required phrases. The mini retrieval benchmark used a different corpus and included prompt tuning on those questions. Their scores are not comparable with Beacon v1.

## Add a run

Start at the repository root. [Run the evaluation CLI](../README.md#evaluation) or export an existing run. Generating reports from exports makes no API calls.

```bash
uv run python -m scripts.evaluation_report evaluation.json
uv run python -m scripts.evaluation_report evaluation-results/high.json --baseline evaluation-results/low.json --baseline evaluation-results/medium.json
```

By default each command writes an English Markdown report and a matching configuration under `benchmarks/YYYY-MM-DD/`. Filenames use the start time in UTC, suite name and short run ID. Use `--output` to write a one-off report elsewhere. Keep original answer exports and human review sheets in the local `evaluation-results/` directory, which Git ignores.

To replay the offline sweep with the recorded settings, start PostgreSQL and run the following command.

```bash
uv run python -m scripts.evaluate --temporary --config benchmarks/2027-01-02/104635-keyword-aaaa06c2.json
```

Strict replay checks the source, dataset and settings, including `MINIMAX_RPM=100` for this snapshot. Earlier archives predate changes to budgeting and provider limits. For a new run after code changes use `--config datasets/eval/v1/keyword.json`. The low-effort run predates the change to the default effort. To repeat any of the three protocols on current code, set both effort variables to the desired level for a single command. Live runs consume quota. Use a fresh output filename to keep earlier measurements.

```bash
LLM_ANSWER_EFFORT=high LLM_UTILITY_EFFORT=high uv run python -m scripts.evaluate \
  --temporary --suite keyword-dev --budget-usd 0.05 --output high-repeat.json
```
