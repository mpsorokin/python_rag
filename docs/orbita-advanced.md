# Orbita expansion to 988 documents

The local workspace now contains **988 searchable files**. The [new collection](../datasets/orbita/advanced/) adds 800 Markdown files to the original 188. They describe 100 fictional processes. Each process has eight linked documents with different purposes, dates and levels of detail. Use the first part of the code, for example `SET-01`, in **Документы** to browse the whole case.

| Area | Prefix | Example |
| --- | --- | --- |
| Settlement | SET | Splitting a payment after a basket line is cancelled |
| Stock control | WH | Picking the closest expiry date subject to shelf-life constraints |
| Delivery | LOG | Missing temperature readings between hubs |
| Catalog | CAT | Distinguishing two products with the same manufacturer code |
| Promotions | PRM | Removing excluded brands before checking coupon eligibility |
| Returns | RET | Reviewing a return after an intermediate repacking |
| Merchant operations | BIZ | Assigning open disputes after ownership changes |
| Analytics | DAT | Recomputing a cohort after a late event |
| Integrations | INT | Resuming a download after an archive changes |
| Internal services | PPL | Returning assets during an office closure |

Each area has ten cases and 80 files. The last digit of the document ID identifies its role. The sequence covers a policy, event contract, reconciliation, incident analysis, recovery instructions, acceptance scenarios, pilot metrics and a decision record. The records use recurring layouts and shared case data. Local Qwen3 helped draft illustrative comments. The collection is synthetic and has not undergone independent editorial review.

## Worked example

The `SET-01` case deals with splitting a basket payment across merchants. The [reconciliation](../datasets/orbita/advanced/SET-013%20Ведомость%20расхождений%20—%20Раздельная%20выплата%20за%20корзину.md) starts with 1,554 rows and removes 31 technical duplicates. Of the 20 discrepancies, 18 were resolved. Two discrepancies and 20 missing counterpart records remained open. The separate calculation example in the same file is excluded from these totals.

The [pilot report](../datasets/orbita/advanced/SET-017%20Анализ%20отклонений%20—%20Раздельная%20выплата%20за%20корзину.md) shows a 39.40% relative reduction, above the 18% target. The pilot's 3.03% manual review rate still exceeded the 3% ceiling. The [decision](../datasets/orbita/advanced/SET-018%20Смена%20редакции%20—%20Раздельная%20выплата%20за%20корзину.md) therefore keeps the new check at 10% of groups. It separately changes the assignment deadline from 90 to 75 minutes at 12:00 UTC on September 14, 2026. A case opened at 11:59 keeps the earlier deadline.

## Publication checks

The [new manifest](../datasets/orbita/advanced-manifest.jsonl) is separate from the [original manifest](../datasets/orbita/manifest.jsonl) so earlier benchmarks can still verify their inputs. We verified unique names, IDs and SHA-256 digests, resolved 2,400 Markdown links and checked the uploaded bytes against the manifests. The [published inventory](../datasets/orbita/results/advanced.json) records index version 1176. The original 188 files retained version 2. Each new file was published at version 1.

| Measure | Before | After |
| --- | ---: | ---: |
| Documents | 188 | 988 |
| Markdown files | 139 | 939 |
| Searchable chunks | 1,665 | 6,734 |
| Indexed tokens | 83,333 | 899,906 |

## Retrieval on the new material

The [case check](../orbita/cases.py) sends one hybrid retrieval query per case, without a document filter. It uses the process title and exception condition. A hit must contain the entire prescribed action in a file from the same case after normalizing case and whitespace. The action ranked first in **49/100**, appeared in the top five in **85/100** and appeared in the top 20 in **99/100**. PPL-08, the office closure question about a device still under repair, missed at depth 20.

These [100 probes](../datasets/orbita/results/cases-988.jsonl) reuse wording from the policies and measure retrieval only. They do not measure free-form answer quality or independent paraphrases.

## Effect on the original 200 questions

We reran the [same questions](../datasets/orbita/questions.jsonl) locally with the same Qwen3 models, hybrid search, 20 candidates, a five-chunk context and the [v2 scoring rules](orbita-rag-v2.md). All 230 labeled quotes were present in the published index. The questions still target the first 188 documents. This comparison measures interference from additional material. No calls to MiniMax were needed for ingestion or either evaluation.

| Measure | [188 files](../datasets/orbita/results/188-v2.jsonl) | [988 files](../datasets/orbita/results/988-v2.jsonl) |
| --- | ---: | ---: |
| All labeled passages in top five | 200/200 | 195/200 |
| All labeled passages in top 20 | 200/200 | 197/200 |
| Required terms and all citations | 198/200 | 192/200 |
| Same combined check on two-document questions | 29/30 | 26/30 |
| Refusals on answerable questions | 0/200 | 4/200 |

The combined score fell three percentage points. For ORB-Q159, an assignment deadline from a warehouse decision displaced the user token lifetime. For ORB-Q008, the current policy ranked first, yet the model gave the archived insurance rate. ORB-Q153 still cited a different passage that supports the same decision. Improving the ranking of similar sections and distinguishing current rules from archived rates remain separate problems. The production-facing Flash model was outside this evaluation.

To reproduce the comparisons, see [setup and evaluation](../orbita/README.md). In the [local app](http://127.0.0.1:5173/) open **Лаборатория → 200 вопросов → RAG v2 · 188 и 988 документов**.

![Eight related records for one case](../frontend/docs/advanced.png)
