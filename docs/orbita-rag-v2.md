# Orbita RAG v1 and v2 on the same 200 questions

**January 2, 2027 · 188 documents · 1,665 published chunks · local inference**

V2 answered all 11 questions that v1 declined. Each recovered answer contained the required terms and cited the labeled passages. On questions requiring two documents, the same combined check rose from **25/30 to 29/30**. The result across all questions rose from **185/200 to 198/200**. Both versions declined all 20 controls when we withheld the relevant documents.

The live application now uses **MiniMax-M3.1-Flash**. We verified it separately with three browser requests. All results in the main comparison below come from local Qwen3 inference.

These are regression results on a synthetic development set. We inspected failures and tried several prompts on these questions. The 99% combined pass rate measures agreement with the fixed labels. Estimating reliability on unfamiliar questions requires independent data.

[Questions and reference passages](../datasets/orbita/questions.jsonl) · [V1 responses](../datasets/orbita/results/188.jsonl) · [V2 responses](../datasets/orbita/results/188-v2.jsonl) · [V1 controls](../datasets/orbita/results/controls-v1.jsonl) · [V2 controls](../datasets/orbita/results/controls-v2.jsonl) · [Run instructions](../orbita/README.md)

## Results

| Measure | V1 | V2 | Change |
| --- | ---: | ---: | ---: |
| Questions with every reference passage in the hybrid top five | 195/200 | 200/200 | +5 |
| Individual reference passages in the hybrid top five | 225/230 | 230/230 | +5 |
| Answered | 189/200 | 200/200 | +11 |
| Refusals on answerable questions | 11/200 | 0/200 | −11 |
| All labeled passages cited | 186/200 | 198/200 | +12 |
| All required terms in an answer | 187/200 | 200/200 | +13 |
| **Required terms and all labeled passages cited** | **185/200 (92.5%)** | **198/200 (99.0%)** | **+6.5 pp** |
| Correct refusal with evidence withheld, separate controls | 20/20 | 20/20 | 0 |

| Two-document questions only | V1 | V2 |
| --- | ---: | ---: |
| Both passages in the hybrid top five | 26/30 | 30/30 |
| Refusals | 3/30 | 0/30 |
| Both labeled passages cited | 26/30 | 29/30 |
| Required terms and both passages cited | 25/30 (83.3%) | 29/30 (96.7%) |

Across the other groups, the combined check rose from 141 to 149 of 150 single-document questions and from 19 to 20 of 20 questions about the expansion. Fourteen questions started passing, one stopped passing and one missed in both runs. The [offline scorer](../orbita/score.py) lists the paired changes by question ID.

## Why the results changed

**A five-passage context needs room for the second subject.** V1 found every labeled passage somewhere in the first 20 results. Five questions lost one passage at the cutoff of five. V2 keeps the leading hybrid hit and looks for evidence for up to three parts of a question within the same authorized candidate pool. It scores word overlap with passage text and headings, with a discount for lower original ranks. When a single file occupies most of the window, one high-ranking vector result from another file can move up. The original fusion scores and stage ranks remain available for inspection. This [ranking step](../app/rag/retrieval/coverage.py) adds no inference calls.

| Question | Passage outside the old window | V1 rank | V2 rank | Observed outcome |
| --- | --- | ---: | ---: | --- |
| ORB-Q062 | Shift handover | 6 | 2 | V2 gives Tuesday at 11:00 UTC. |
| ORB-Q155 | Annual training allowance | 10 | 2 | V2 cites €900 for training and €250 for developer tools. |
| ORB-Q164 | Payment service owner | 13 | 2 | V2 names the team and gives the 72-hour retention period. |
| ORB-Q173 | Seats in the Start plan | 7 | 3 | V2 gives three seats and the Business allowance of 15 warehouses. |
| ORB-Q180 | Payment service owner | 8 | 3 | V2 names the team alongside the 23 duplicate charges. |

The first result contained at least one reference passage in 190/200 cases in both runs. Hybrid MRR@20 moved from 0.9710 to 0.9727. First-hit metrics largely missed the improvement in coverage. Keyword and vector search remained at 190/200 and 197/200 respectively for all required passages in the top five.

**Better retrieval alone would have left seven refusals unresolved.** In seven of the eleven v1 refusals the diagnostic top five already contained all required evidence. The [answer pipeline](../app/rag/pipeline.py) now uses [English](../app/rag/prompts/answer-v2.md) and [Cyrillic](../app/rag/prompts/answer-v2-cyrillic-evidence.md) instructions. They ask for a cited answer per fact, application of explicit thresholds, and a partial answer when only some facts are supported. Numeric citation examples matter. An early placeholder-based prompt often produced invalid references and failed citation validation.

For stateless hybrid lookups without graph retrieval, a code and a strong lexical match can narrow the generation context. If a question has several parts, each part must independently point to a distinct passage with the same code before narrowing. Those passages go to the model in question order. Otherwise the broader candidate list stays available. This scope matters when one clause names an error and another asks about a separate plan.

- **ORB-Q001** now applies a rule that takes effect after two full years to an employee with three years of service, giving 31 days of leave.
- **ORB-Q031** now cites the passage giving 35 ms. V1 cited the earlier 180 ms measurement.
- **ORB-Q169** now gives both the five-minute acknowledgement deadline and the 20-minute update interval with separate citations. V1 included both numbers but denied knowing the interval. An intermediate v2 prompt also missed the interval even with both passages at ranks one and two. The final run supplied the two relevant SEV1 passages in question order.

## What the two misses mean

We kept the original labels and scoring rules. In both misses, the cited file contains another passage supporting the answer.

- **ORB-Q148** missed in both runs. The model cited chunk 2 of MTG-003, which describes the pilot group. The reference uses the opening meeting summary. Both name the same group.
- **ORB-Q153** is the sole regression under the combined rule. V2 gave 10:30 UTC and the second working day. It cited HR-005 and the decision in chunk 5 of MTG-005. The label requires the retrospective summary in chunk 0. V1 also cited that summary. The first sentence of v2 is grammatically awkward.

All 200 v2 answers cited every expected filename. A filename match can still hide an unsupported claim, as ORB-Q031 showed in v1. The stricter passage check and human review remain useful.

## Method and limits

We used the archived **188-file** v1 run from the [original corpus audit](orbita-rag.md), then ran all 200 questions again through local FastAPI on the same [published inventory](../datasets/orbita/results/reindex.json), index version 376. The question text, IDs, 230 evidence quotations and required terms stayed fixed. The [benchmark](../orbita/bench.py) verifies source hashes and resolves each quote to published chunks. It passes only the question to `/ask`. No reference answer or expected document ID enters generation.

Both runs used [local llama.cpp servers](../orbita/compose.yml) with Qwen3-Embedding-0.6B Q8_0 and Qwen3-4B-Instruct-2507 Q4_K_M, temperature zero, seed 42, two concurrent clients and required citations. Each question triggered three `/retrieve` diagnostics at depth 20 and a stateless hybrid `/ask` with up to five chunks. Query rewriting, multi-query expansion, graph retrieval, reranking, adaptive retrieval, agents and semantic answer caching were disabled. Every saved answer had positive input token usage. The v2 runner rejects degraded responses and cached answers.

A passage match requires the full reference quote in a single chunk of the expected file after normalization of case and whitespace. Diagnostic ranks describe search results. The actual context can omit duplicates, distractors or passages beyond the token budget. Citation coverage checks the chunks actually cited. The combined check also requires `answered` and at least one alternative from every `must_include` group after removing numeric citation markers. This cannot reliably detect negation, wrong units or a claim attached to the wrong citation.

For a separate refusal check we repeated ORB-Q181–200 with [an allowlist of 100 original files](../orbita/controls.py) spanning the base corpus. The API accepts at most 100 explicit document IDs. Every expansion source was excluded. Both versions returned `insufficient_context` for all 20. The controls reuse known questions and cover only this kind of missing evidence. A broader test should include unseen questions and conflicting policies.

### When only one file is accessible

For each of the 30 two-document questions we allowed access to the first reference file alone, then the second alone. This produced [60 additional requests](../orbita/partial.py). A partial answer was possible in each case. We compared the general v2 instructions with an [excerpt prompt for an explicit single-file filter](../app/rag/prompts/answer-v2-excerpts.md). The latter asks for supported excerpts from the selected file and an acknowledgement of any missing information. It is used for Cyrillic questions with one document ID. This path is separate from the unrestricted 200-question run.

| Local partial-access measure | [General v2 prompt](../datasets/orbita/results/partial-before-scope.jsonl) | [Single-file prompt](../datasets/orbita/results/partial-v2.jsonl) |
| --- | ---: | ---: |
| Answered | 35/60 | 58/60 |
| Cited the available labeled passage | 34/60 | 57/60 |
| Refused | 25/60 | 2/60 |

For ORB-Q171 with only SEC-005 available, the earlier response reused the 24-hour publication lead time as a rotation interval. The excerpt response gives the publication rule and flags the missing information. The two remaining refusals were ORB-Q166 with OPS-002 and ORB-Q178 with FIN-004. For ORB-Q175 with SUP-001 the model cited a possible cause in place of the labeled error definition. No response cited a file outside the active filter. The partial-access count checks citation coverage and does not establish that every additional claim is supported.

### Token usage and latency

| Observed server-side cost for 200 answers | V1 | V2 |
| --- | ---: | ---: |
| Total input tokens | 149,370 | 172,955 |
| Total output tokens | 6,823 | 3,777 |
| Median / p95 answer latency | 513.5 / 1,725 ms | 449 / 1,002 ms |
| Median / p95 for two-document answers | 948.5 / 2,415 ms | 899.5 / 1,238 ms |

The new instructions increased input tokens while outputs became shorter. Latency excludes diagnostics, which can warm retrieval and embedding caches. Repeated local inference can vary with batching. The observed timings come from one saved run per version and do not establish a speedup.

## Three live MiniMax checks

The [live browser test](../frontend/tests/flash.spec.ts) opened the regular reader interface, sent each question in a new temporary chat and verified the requested facts and filenames. Local retrieval supplied the context to MiniMax-M3.1-Flash. The two backends share the published index and keep separate answer models and cache entries. No Flash request was used in the bulk benchmark.

| Question | Observed live answer | Cited documents |
| --- | --- | --- |
| ORB-Q155 | €900 per year for training and €250 for developer tools | HR-011, FIN-006 |
| ORB-Q169 | Acknowledge within five minutes and update every 20 minutes | OPS-018, OPS-019 |
| ORB-Q001 | 31 days after three years of service | HR-001 |

The workspace usage endpoint recorded three MiniMax-M3.1-Flash answer calls with 2,907 input tokens and 217 output tokens. The application's cost calculation was $0.00043989. Actual billing depends on the provider account. These three selected cases verify the integration. They cannot establish a full-set Flash score.

[Live chat screenshot](../frontend/docs/flash-answer.png) · [Model setup and local-only mode](../orbita/README.md)

## Inspect the evidence

Run `uv run python orbita/score.py` to recompute the comparison offline. In the [local client](http://127.0.0.1:5173/), open **Лаборатория → 200 вопросов**. Filter by **Два источника**, **Ответ вместо отказа** or **Потерянные цитаты**. The cards track citation coverage and refusals. The scorer also checks required terms. The original 150-to-188 comparison is available under **Расширение базы**.

![The two budgets in ORB-Q155 and the cited passages in the local client](../frontend/docs/comparison.png)
