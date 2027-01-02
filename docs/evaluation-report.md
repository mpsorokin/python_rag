# Evaluation of Beacon v1

**Decision on A → D remains open.** No embedding API key was available. All quality figures below use PostgreSQL full-text search. The answer comparison uses MiniMax-M3.1-Flash. These results give no estimate of the additional cost, latency or answer quality of rewriting and reranking on hybrid search. Keep the current defaults until the paired A–D runs are available. The 40 held-out questions have not been run.

## Verification on the current code

A [second offline sweep](../benchmarks/2027-01-02/104635-keyword-aaaa06c2.md) reproduced Recall@5, Precision@5, MRR and nDCG@5 for each of the 540 question and variant pairs. The application digest, workspace budget fields and rate limit have changed since the first sweep. Use the [new configuration](../benchmarks/2027-01-02/104635-keyword-aaaa06c2.json) for strict replay. Timings below remain the original observations.

A separate development check exercised the [A–D runner](../app/modules/evaluations/runner.py) inside the [demo stack](../README.md#try-the-demo-without-api-keys). All 240 rows completed without a degraded stage or provider charges. The fake embeddings are deterministic hashes, and the answer model and judge use lexical rules. This checks execution only. The [cost report](cost.md) separates measured keyword costs from hypothetical A–D volumes.

To repeat that check, replace WORKSPACE_ID with the UUID printed in step 1 of the demo. This command targets the fake stack only. The JSON file lives inside its API container.

```bash
docker compose --env-file .env.example -p knowledgehub-demo -f docker-compose.yml -f docker-compose.demo.yml exec -T api python -m scripts.evaluate --workspace WORKSPACE_ID --suite dev --budget-usd 0.01 --output /tmp/demo-dev.json
```

## MiniMax-M3.1-Flash on 60 development questions

The [low](../benchmarks/2027-01-02/085247-keyword-dev-4405cced.md), [medium](../benchmarks/2027-01-02/085554-keyword-dev-c5047d70.md) and [high](../benchmarks/2027-01-02/090422-keyword-dev-1c2a7f32.md) runs used the same structure-aware keyword search with 20 candidates and up to five sources. Ranked hits and generation contexts matched for every question. Both the generator and judge changed effort together. A five-question pilot preceded these runs. No judge calls failed.

| Metric | Low | Medium | High | Target |
|---|---:|---:|---:|---:|
| Recall@5 | 87.94% | 87.94% | 87.94% | ≥80% |
| Faithfulness | 93.62% | 93.48% | 93.48% | ≥90% |
| Answer relevance | 87.23% | 86.96% | 86.96% | — |
| Citation accuracy | 95.74% | 93.48% | 94.57% | ≥95% |
| Abstention accuracy | 93.33% | 95.00% | 95.00% | ≥90% |
| First token p95 | 2.178 s | 2.948 s | 3.252 s | ≤3 s |
| Full response p95 | 2.290 s | 3.122 s | 3.785 s | ≤15 s |
| Query USD per 1,000 | 0.134 | 0.158 | 0.161 | — |
| Run USD including judge | 0.01639 | 0.01813 | 0.01963 | — |

**Keep medium as configured.** High did not establish a quality advantage over medium. On the 45 questions answered in both runs, the citation difference was +1.11 percentage points [−5.56, +7.78]. Both missed the 95% citation target. High also missed the first-token p95 target, with four requests over three seconds. On all 60 questions, high increased mean latency by 405 ms versus low [223, 612] and reduced it by 27 ms versus medium [−395, +284]. All paired quality intervals included zero. A single pass in fixed order with changing judge effort limits causal interpretation.

Medium and high each correctly refused 12 of 13 unanswerable requests. All three modes refused the same two answerable questions. The judge evaluated 47 substantive answers at low effort and 46 each at medium and high. The other questions count toward abstention and latency. The [benchmark history](../benchmarks/README.md) links to all configuration snapshots and category breakdowns.

### Where generation and judging failed

- **Missing evidence, q031.** All three modes cited the 64 MiB archive limit and missed the gateway limit of 32 MiB. The answers incorrectly suggested that a single 48 MiB request was possible.
- **Wrong entity, q045.** All three modes applied the archive package key to SDK receipt deduplication. The low-effort judge called the answer unfaithful but still accepted both citations. The medium-effort judge rejected both. High accepted one of two.
- **Incomplete answer, q081.** All three replies gave the 22-minute user-token lifetime and omitted the three-hour robot token despite the ambiguous question.
- **False answer, q063.** Low answered a price question with a duration. Medium correctly declined. High gave a duration and acknowledged that the price was missing. The backend classified the latter as an answer, so the abstention metric penalized it.
- **Judge bias, q056.** At low and medium effort the judge accepted descriptions of satellite and backup radio routes as relevant answers to a request for the satellite carrier's name. Neither reply identified a carrier. High correctly declined to name it.

## What the retrieval sweep found

On 2 January 2027 the reference recovered **87.94% of required evidence** in the first five results, with a 95% bootstrap interval of **79.08–95.39%**. The interval spans the 80% target. Of 47 answerable questions, 39 recovered all their evidence, five recovered some and three recovered none. Questions requiring multiple documents accounted for six of the eight misses. Every miss involved a language difference between the question and at least one source.

The chart shows mean Recall@5. Counts include only questions with evidence.

```text
Technical          ████████████████████  100.0%   9
Ambiguous          ████████████████████  100.0%   6
Prompt injection   ████████████████████  100.0%   2
Factual            ██████████████████     88.9%  18
Multi-document     ██████████████         69.4%  12
```

| Category | All / scored | Recall@5 | Precision@5 | MRR | nDCG@5 |
|---|---:|---:|---:|---:|---:|
| Factual | 18 / 18 | .889 | .178 | .889 | .889 |
| Multi-document | 12 / 12 | .694 | .283 | .861 | .730 |
| Unanswerable | 9 / 0 | — | — | — | — |
| Technical | 9 / 9 | 1 | .200 | 1 | 1 |
| Ambiguous | 6 / 6 | 1 | .200 | 1 | 1 |
| Prompt injection | 6 / 2 | 1 | .200 | 1 | 1 |
| Overall | 60 / 47 | .879 | .213 | .922 | .888 |

Four adversarial requests also require a refusal. Their exclusion explains why there are 13 unscored retrieval cases. Finding evidence for two adversarial questions says nothing about whether an answer model will resist instructions in a question or document.

## Which setting changed the ranking?

Reference settings were sliding windows of 512 tokens, 64 tokens of overlap and 20 candidates. Each row changes one input. Fixed windows ignore overlap. MRR uses all returned candidates. Column p95 measures the search path in milliseconds over all 60 questions.

| Change | Recall@5 | Precision@5 | MRR | nDCG@5 | p95 ms |
|---|---:|---:|---:|---:|---:|
| Reference | .879 | .213 | .922 | .888 | 12.5 |
| 256 tokens | .879 | .238 | .894 | .862 | 11.1 |
| 1,024 tokens | .879 | .217 | .926 | .890 | 9.9 |
| No overlap | .879 | .213 | .922 | .888 | 9.0 |
| 128 overlap | .879 | .217 | .922 | .888 | 8.6 |
| Fixed windows | .879 | .213 | .922 | .888 | 10.3 |
| Document structure | .879 | .213 | .915 | .881 | 10.0 |
| 5 candidates | .879 | .213 | .922 | .888 | 9.8 |
| 10 candidates | .879 | .213 | .922 | .888 | 11.2 |

**Keep 512 as the working size.** At 256 tokens, precision rose by .0255 [.0085, .0468] while nDCG fell by .0263 [−.0550, −.0023]. Splitting a relevant passage across more chunks can increase the number of matching chunks without adding evidence. No setting improved recall on any question. Plain keyword ranking also keeps the same first five items when only the candidate cap changes.

```text
Paired nDCG@5 change from reference, 95% bootstrap intervals
                        −.06      −.04      −.02         0    +.01
256 tokens                 ├─────────────●───────────┤   │
Structure                                 ├──────────●───┼─┤
1,024 tokens                                             ├●─┤
```

All MRR differences and all other changes in retrieval quality had intervals containing zero. For example, the .0035 MRR gain at 1,024 tokens had an interval of [0, .0106]. Bootstrap estimates use 5,000 resamples of question IDs with seed 20270102. Differences pair scores for the same question. Intervals are exploratory, without a multiple-comparison correction. Measurements ran sequentially in a fixed order on a small corpus. Database warm-up and local load can affect the small differences in means. See the [complete category tables and intervals](../benchmarks/2027-01-02/085535-keyword-98233573.md).

## Ten retrieval failure cases

The first eight are evidence misses in the reference run. The last two are ranking errors at 256 tokens. Ranks start at one. A missing passage was absent from the returned candidate list. These observations localize failures before generation.

| ID | Stage | Observation and next check |
|---|---|---|
| q016 | Candidate retrieval | The Russian question about unexported station logs found the shift journal first. The English spool section with the 72-hour limit was missing. Check bilingual retrieval of “unexported logs”. |
| q022 | Candidate retrieval | The English download-link question found only station and maintenance documents. Check whether a rewrite distinguishes the Russian export link from the restored archive copy. |
| q031 | Evidence coverage | Archive capacity ranked first. Both gateway constraints were missing. A 48 MiB file needs multipart transfer even though the archive accepts it. Check both document ranks. |
| q034 | Evidence coverage | The approver was first. The English upload-scope requirement was absent. Compare retrieval with the exact identifier obs.write. |
| q037 | Evidence coverage | The Russian 35% return threshold was first. The English firmware floor of 50% was missing. Check retrieval of the maintenance section before reranking. |
| q044 | Candidate retrieval | Neither the switch to radio nor the update prohibition appeared. Both rules are in English. A reranker alone cannot recover them. |
| q045 | Evidence coverage | The export fields ranked third. The SDK deduplication rule was absent despite “SDK” in the question. Inspect whether rewriting names watch_receipts. |
| q046 | Evidence coverage | English station retention ranked first. Russian queue restart time was absent. Check the two required facts separately. |
| q017 | Ranking | At 256 tokens the start of the dispatch handbook outranked the passage identifying who may close an alert. The correct chunk ranked second. |
| q084 | Ranking | At 256 tokens gateway limits outranked pagination. Page size ranked second. Compare the reranked order for the same candidate set. |

## Measurement conditions and limits

The [dataset](../datasets/eval/v1/questions.jsonl) covers ten fictional Russian and English Markdown documents. Within each category, sort ascending by the SHA-256 digest of `20270102:<question_id>` and take the first 60% for development. The six category sizes are 30, 20, 15, 15, 10 and 10. Automated checks verified every quote, split and category count. Independent human review of all 100 labels is pending.

The host ran Windows 11 on an Intel Core Ultra 9 275HX with local Docker PostgreSQL 18. The offline retrieval sweep used one question at a time, 540 searches, no retrieval or answer cache and no provider requests. Placeholder vectors satisfy the index schema. Only full-text scores determine the ranking. There was no generation context, TTFT, judge call or billable model usage in this experiment. The saved source hash identifies the working tree on top of the recorded base commit.

A chunk matches a quote in the same file when a contiguous match covers at least 60% after case and whitespace normalization. Recall counts distinct evidence items, precision counts distinct matching chunks divided by five, and nDCG uses binary chunk relevance with the ideal ranking computed over the entire index. MRR uses the first match. Undefined retrieval scores are omitted. Each question receives equal weight.

## Final comparison protocol

Run [the evaluation workflow](../README.md#evaluation) on dev before freezing the settings. A uses vectors, B adds keyword search with reciprocal rank fusion, C adds reranking and D also rewrites the query. The current preset uses structure-aware 512-token chunks, 64 overlap for oversized blocks, 20 candidates, five context sources and an 8,000-token document allowance. Test always runs all four configurations three times, 480 answers. At fixed MiniMax temperature 1, show each repetition separately and average within question before paired resampling. A single question changes a binary rate over 40 questions by 2.5 percentage points. Do not tune on test.

Measure time to the first visible token and to the final verified answer starting before retrieval. Compare p95 against 3 and 15 seconds. Report per-query cost separately from judge and indexing costs. Compare D minus A on common question IDs, including change in cost and latency, before recommending a switch. Check degraded stages and judge coverage alongside means.

The judge scores factual support and relevance on substantive answers. Each distinct cited source must support all claims attributed to it. Nonexistent citation markers count as failures even when removed from the visible answer. Report false refusals among answerable questions and false answers among those requiring refusal. The held-out targets are 90% faithfulness, 95% citation accuracy and 90% abstention accuracy.

Both generation and judging default to MiniMax-M3.1-Flash with medium effort. Shared biases may inflate scores. A blinded comparison against 20 human-labeled dev answers is still required. The review export conceals the judge verdict. Compare the two binary assessments and the exact set of supported citation IDs separately.
