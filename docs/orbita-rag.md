# Orbita retrieval and answer audit

This report records the original v1 corpus expansion. See the [v1 to v2 comparison](orbita-rag-v2.md) for the subsequent retrieval and answer changes on the same 188 files.

**January 2, 2027 · Local FastAPI deployment · 150 → 188 documents · 200 paired questions**

Hybrid search found every required passage in its first five results for **195 of 200 questions** after expansion. The answer model cited every required passage on **186** questions. **185** responses also contained all expected answer terms. This last number is an automated check. A response can contain the right number and still contradict it.

The clearest weakness was answering questions that need two documents. Both passages made the first five results in **26 of 30** cases. The other four questions lost the second fact below the context cutoff in both runs. Seven of the eleven final refusals occurred even when the diagnostic search returned all evidence in the first five results. Improving retrieval alone would leave these cases unresolved.

[Corpus manifest](../datasets/orbita/manifest.jsonl) · [Final references](../datasets/orbita/questions.jsonl) · [Baseline references](../datasets/orbita/questions-150.jsonl) · [150 traces](../datasets/orbita/results/150.jsonl) · [188 traces](../datasets/orbita/results/188.jsonl) · [Run instructions](../orbita/README.md)

## Corpus and controls

Orbita is a fictional commerce software company. Its [initial 150 files](../datasets/orbita/base/) cover engineering (30), people operations (20), platform operations (20), security (15), product (15), support (15), finance (10), legal operations (10), incident records (10) and meeting minutes (5). Monetary limits are in euros and clock times use UTC. There are no real customer records. Each document has a stable code, a responsible team, a primary decision or rule and supporting material. A local model helped draft illustrative sections. The reference facts were specified separately from those sections.

Adding [38 files](../datasets/orbita/expansion/) rounds 37.5 up to the next whole document, a 25.3% increase. The additions include archived rates, similar error codes, plan limits, a payment sandbox, delivery exceptions, a contract, a stock transfer and a scanned handover record. Twenty supply previously missing facts. The other eighteen test competition from closely related material. Four archived documents explicitly describe superseded rules.

The question text and IDs are identical in both snapshots. ORB-Q001–150 require one base file each, ORB-Q151–180 require two, and ORB-Q181–200 have no supporting document in the baseline. The latter have empty evidence and null answers in the baseline labels. Every final question has an answer, one or two source filenames, verbatim quotations and required terms. Only the files in the two corpus directories went through the upload endpoint. The question sets, results and manifest stayed outside the search index.

| FastAPI measurement | Initial | Expanded | After full reindex |
| --- | ---: | ---: | ---: |
| Ready and searchable documents | 150 | 188 | 188 |
| Published chunks | 1,344 | 1,665 | 1,665 |
| Indexed tokens, including overlap | 65,801 | 83,333 | 83,333 |
| Source bytes | 408,650 | 742,001 | 742,001 |
| Document version | 1 | 1 | 2 |
| Workspace index version | 150 | 188 | 376 |

The final inventory contains 139 Markdown files, 37 HTML files, 7 CSV files, 2 PDFs, 1 DOCX, 1 TXT and 1 PNG. The seed client checked SHA-256 values against the manifest and submitted all 188 reindex requests through FastAPI. Submission through final version verification took 35.7 seconds with a warm embedding cache. Every document advanced one version. Both runs checked the exact text of every labeled quote in a published chunk of the named file, **210/210** and **230/230** respectively.

Additional smoke checks outside the 200 questions found all 18 remaining files within five hits when queried by title. The OCR path recovered the six headset kits from ORB-ACT-31 and the answer cited EXT-038. The OCR transcript contains spacing errors and a misread code in the footer. This single scan cannot establish general OCR quality.

## Method

The isolated Compose project ran on an NVIDIA RTX 5070 Ti. Two llama.cpp CUDA servers hosted Qwen3-Embedding-0.6B Q8_0 (1,024 dimensions) and Qwen3-4B-Instruct-2507 Q4_K_M. Model files are pinned by revision and SHA-256. The workspace allowed no external data recipients, provider keys were empty, and cloud fallback was disabled. External model API cost was **$0**. Local compute and storage costs are excluded.

The workspace used structure-aware chunking with a 256-token limit and 32-token overlap. Each question triggered independent keyword, vector and hybrid `POST /retrieve` calls with a depth of 20, then a stateless `POST /ask` with hybrid search, up to five context chunks, required citations and temperature zero. Reranking, rewriting, query expansion, graph search, adaptive retrieval, agents and semantic answer caching were disabled. Two workers processed the questions. This produced 1,200 diagnostic searches and 400 answer calls across the paired runs. The diagnostics can warm the embedding cache before the answer. Timings are server-reported `/ask` latencies and exclude the three diagnostic calls.

- **First hit** means rank one contains at least one labeled quote. MRR@20 uses the first matching rank and gives zero when no quote appears.
- **All @K** requires a match for every labeled quote within K results. A match needs the full quote in one chunk of the expected filename after case folding and whitespace normalization. This is stricter than the project's optional partial-overlap match. Diagnostic ranks approximate the generation context. The context builder can skip repeated passages or passages over the token budget.
- **All cited** requires all labeled quotes in the chunks actually cited by the answer. The scorer matched source chunk IDs to the published version before saving portable filenames and zero-based chunk indices.
- **Terms + citations** also requires `answered` and every `must_include` group. Alternatives within a group are separated by a vertical bar. The [scorer](../orbita/score.py) removes numeric citation markers, normalizes decimal separators and checks numeric boundaries. It allows lexical stems. It cannot resolve negation, contradictions, units or every written-out numeral.

## Paired results

The first two columns compare the same 180 answerable questions. The final column adds the twenty newly answerable questions. All counts below exclude baseline questions without evidence.

| Measure | 150 files, shared 180 | 188 files, shared 180 | 188 files, all 200 |
| --- | ---: | ---: | ---: |
| Hybrid, all @5 | 176 (97.8%) | 175 (97.2%) | 195 (97.5%) |
| Hybrid, all @20 | 180 | 180 | 200 |
| Answered | 174 | 170 | 189 |
| Insufficient context | 6 | 10 | 11 |
| All cited | 171 | 167 | 186 |
| All terms in an answered response | 172 | 168 | 187 |
| Terms + citations | 171 (95.0%) | 166 (92.2%) | 185 (92.5%) |

On the shared questions the combined check fell **2.8 percentage points**. Two questions started passing (041, 169) and seven stopped passing (026, 031, 055, 062, 095, 103, 162). Only 062 lost full hybrid coverage at five. The other changes involve answer selection, wording or attribution. This single pair of runs cannot isolate the effect of extra documents from generation variability.

All 20 withheld questions returned `insufficient_context` before expansion. After expansion all 20 new passages ranked first in each search mode and 19 responses passed the combined check. ORB-Q193 still refused despite retrieving the first Saturday of the quarter. The two travel policies remained distinguishable. ORB-Q116 returned €65 for 2026 and ORB-Q181 returned €50 for 2025.

| Final retrieval, 200 questions | First hit | All @5 | Quotes @5 / 230 | All @20 | MRR@20 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Keyword | 187 | 190 | 220 | 199 | 0.9584 |
| Vector | 185 | **197** | **227** | 199 | 0.9617 |
| Hybrid | **190** | 195 | 225 | **200** | **0.9710** |

Hybrid ranked the first relevant passage highest on average. Vector search put all required evidence in five slots for two more questions. Only hybrid generation was tested. The table supports a comparison of retrieval methods, with no measured answer advantage for vector search.

| Final subset | Count | Hybrid all @5 | All cited | Terms + citations |
| --- | ---: | ---: | ---: | ---: |
| One base document | 150 | 149 | 141 | 141 |
| Two base documents | 30 | 26 | 26 | 25 |
| Newly answerable | 20 | 20 | 19 | 19 |

For all 200 calls per run, median latency moved from 574 to 513.5 ms and nearest-rank p95 from 1,355 to 1,725 ms. The final two-document p95 was 2,415 ms. Input and output tokens reported by the model were 146,208 and 6,436 initially, then 149,370 and 6,823. No response was truncated. These measurements describe a warm, two-worker local run.

## What the failures show

| Example | Evidence from the saved trace | Implication |
| --- | --- | --- |
| ORB-Q062 | The shift-change rule moved from rank five to six. The model stopped answering. | Check for multiple similar examples crowding out the rule. |
| ORB-Q155, 164, 173, 180 | One of the two facts ranked 10, 13, 7 and 8 respectively. For 180, the model reported 23 duplicate charges but omitted the owning team. | A correct first hit can hide a missing second document. |
| ORB-Q026, 055, 070, 095, 103, 193 | Each reference ranked first. The model still refused. For 026 it cited the concept of Retry-After in its refusal and confused a retry delay with a license pause. | Check the model's interpretation of paraphrases and grouped rules. Four refusals also switched languages. |
| ORB-Q031 | The answer gave 35 ms but cited the paragraph describing the earlier 180 ms figure. | Filename-only evaluation would overlook this attribution error. |
| ORB-Q148, 162 | An alternative paragraph supports the correct team in 148. In 162 the model wrote five in words and cited both sources. | The strict scorer produces false negatives. Keep the raw responses for review. |
| ORB-Q088, 169 | Both passed the automatic checks. The first conflated two staff seats with three total profiles. The second mentioned the 20-minute interval while denying that the requested interval was known. | A term match can overstate factual correctness. |
| ORB-Q081, 177 | The questions imply review versus completion of a form, or a particular year for an undated hotel limit. | Clarify these labels in a future version and retain this version for comparison. |

## Recommended next experiments

1. Keep hybrid retrieval at 20 candidates and compare document diversity or reranking for two-part questions. From the saved ranks, increasing the cutoff from 5 to 8, 10 and 13 would cover 198, 199 and 200 questions. This is a retrieval-only calculation. Rerun generation to measure attention, latency and citation quality before changing the default.
2. Test a prompt that answers each part separately, respects effective dates, and abstains only on the missing part. Repeat the 20 withheld cases to catch overconfident answers. Include an independent set of negative questions that stays unanswerable after expansion.
3. Review a blinded sample for contradictions and exact source support, allow additional valid passages, and separate numbers from units. The dataset has short sections and mostly direct questions, with one run per configuration. It is suitable for a local regression check. Estimating production accuracy requires independent, less templated queries and longer documents.

Open **Лаборатория → 200 вопросов** in the [local UI](http://127.0.0.1:5173/) and choose **Расширение базы** to compare the saved responses and follow the sources. The UI counts exact citation coverage, so its final figure is 186/200. The stricter term check reduces that figure to 185/200.

![Paired audit in the local web client](../frontend/docs/audit.png)
