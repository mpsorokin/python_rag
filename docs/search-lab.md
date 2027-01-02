# Search Lab and optional features

## Compare two searches

Start the [local demo](../README.md#try-the-demo-without-api-keys) or the development API and open `/search-lab/` on that host. Use an account with an accessible workspace and indexed documents. The demo script creates private random credentials, so create your own account in Swagger for interactive use.

1. Copy the access token from `POST /api/v1/auth/login`. Paste it into the page and select your workspace. Disconnect or reload to remove the token from the page.
2. Start with Vector on the left and Hybrid on the right. Try a short identifier from an uploaded file. Switch to Keyword to compare exact word matches. When using the demo, fake vectors have no semantic meaning.
3. Set Top K independently. Enable reranking, rewriting, keyword multi-query or graph expansion. Compare results with the same filename filter and question. Expand a result to inspect the passage and its position on the other side. The two calls run independently. A concurrent reindex can change the underlying corpus.
4. Check the stage ranks, fallback flags and timings. Missing ranks mean the stage was skipped or did not return this chunk. Reranking leaves earlier scores intact. For multiple queries, the keyword rank is the first matching list's position and the fused rank comes from reciprocal rank fusion. Cached stages can take zero milliseconds.

Only an owner can pass `options` on `POST /api/v1/workspaces/{id}/retrieve`. This prevents a member from enabling extra provider calls through diagnostics. Other members can vary Top K. Every search still passes through membership checks, rate limits and provider budgets. There is no workspace PATCH from the page.

```json
{
  "query": "Как долго действует access token?",
  "top_k": 5,
  "options": {
    "search_mode": "keyword",
    "multi_query_enabled": true,
    "reranking_enabled": false
  }
}
```

## Search and generation options

The switches below default to false. An owner may save them via `PATCH /api/v1/workspaces/{id}` under `settings`. The first four also work as diagnostic overrides. Trial features have no measured production quality guarantee.

| Setting | Behavior |
|---|---|
| `multi_query_enabled` | In keyword mode only, one utility call plans two alternative Russian and English queries. Search the original and distinct alternatives, then merge by rank. On timeout or invalid output, keep the original and report `multi_query` in `degraded`. Inspect `additional_queries`. |
| `adaptive_retrieval` | If Top K is omitted, use the context count for identifiers, half the configured pool rounded up for ordinary questions and the full pool for complex questions. Never go below the context count. Explicit Top K wins. |
| `agentic_retrieval` | In hybrid mode a bounded controller tries keyword search for simple questions with identifiers. If the first chunk contains all identifiers, stop there. Otherwise run hybrid search. Inspect `strategy_steps` and the effective mode. |
| `graph_retrieval` | Build a query-time graph from identifiers and capitalized names in up to ten seed hits. Follow up to two neighbors for one hop with the same keyword filters and fuse results. The `graph` field links co-occurring terms to supporting chunk IDs. Co-occurrence does not establish a factual relation. No persistent graph store is needed. |
| `semantic_cache_enabled` | A second answer-cache lookup requires cosine similarity ≥ 0.985 and identical wording after removing a small set of polite openings. The user, workspace, index, filters, settings, models, ordered chunks and rendered context must match. Numbers and negations remain significant. Only an existing query vector is used. Rewriting, chat history, degradation and regeneration bypass this lookup. |

Set `LLM_COMPLEX_MODEL` to an explicitly chosen entry in [the model catalog](../app/providers/llm/models.toml) to route comparisons, questions with several question marks or at least 30 words to that answer model. Otherwise the normal model handles everything. Routing shares the existing spending policy. The optional model needs its own valid provider configuration. Experiments using the evaluation runner retain their pinned model.

## Paired keyword experiment

On 2027-01-02, the [mini dataset](../datasets/eval/mini) yielded 62 chunks and 25 answerable questions. Five questions without evidence were excluded from recall and reciprocal rank. MiniMax-M3.1-Flash with medium effort generated one [plan per question](../datasets/eval/mini/query-plans.jsonl), without gold labels. The hypothetical passages in that file are synthetic search inputs. Never cite them. Total generation cost from reported usage at catalog rates was **$0.00491853**. The preflight reservation was $0.04149525.

| Ranking inputs | Recall@5 | MRR@20 |
|---|---:|---:|
| Original keyword query | 0.7200 | 0.6574 |
| Original plus bilingual alternatives | 1.0000 | 0.8800 |
| Original plus subquestions | 0.6800 | 0.6540 |
| Original plus hypothetical passage as keywords | 0.7200 | 0.6621 |

The experiment combines lists by RRF with k = 60. Only bilingual multi-query improved both metrics. Decomposition remains an evaluation variant. Keyword matching a hypothetical passage does not measure vector HyDE. The latter requires a separate run with real embeddings before promotion. This small experiment does not estimate end-to-end answer quality or latency. It leaves the held-out v1 questions untouched.

Replay with a local PostgreSQL instance and the development dependencies. The [CI job](../.github/workflows/retrieval.yml) checks the first two rows against these floors and fails on a changed question set or a regression. The default replay calls no external model.

```bash
uv run python -m scripts.compare_queries datasets/eval/mini/query-plans.jsonl --check
```

**Paid options** apply only when requested. Add `--hyde` to embed the documents, original questions and hypothetical passages using the configured OpenAI or Voyage provider and compare vector ranks. Use `--generate` with a new output path to regenerate the plans via MiniMax. Its $0.10 estimated ceiling covers only plan generation. Embedding charges are separate.

## More document formats

- Each CSV record becomes one passage containing its column labels, with a row identifier in the section title. The parser accepts comma, semicolon and tab delimiters, quoted values and embedded newlines. Use unique, nonempty headers. An oversized row fails with `row_too_large` so no columns silently disappear.
- A member can send `{"url":"https://example.org/guide"}` to `POST /api/v1/workspaces/{id}/documents/import`. The server stores a snapshot of HTML, plain text, Markdown or CSV. Reindexing uses the stored copy. The URL itself is not a citation or refresh mechanism. See [network restrictions](security.md#web-imports-and-workspace-policies).
- Upload a scanned PDF with `?ocr=true` or send a PNG or JPEG as a regular upload. The dedicated `ocr` queue uses English and Russian OCR with a 100-page bound and per-page raster limits. The worker image contains Tesseract language data. Text PDFs keep their normal parser unless OCR was explicitly requested. Duplicate checks apply to the original bytes, so choose the PDF mode on first upload.
- Search, chat and citations use recognized text, including text from images and tabular rows. Search Lab can display the original PNG or JPEG beside its transcription via authenticated `GET /api/v1/documents/{id}/image`. Pictures without readable text and spatial diagram reasoning require a separate vision model.

## Private review and corpus queries

The chat author can post `{}` to `/api/v1/messages/{id}/review` to approve the model answer or send `{"correction":"Tokens expire after 15 minutes [1]."}`. Only original citation IDs may be used. The messages endpoint retains the model output and returns separate `reviewed_at` and `reviewed_content` fields. Corrections enter later history for the active variant. Reviewing resets the summary. Reviews do not publish text or train a model.

For read-only statistics use `POST /api/v1/workspaces/{id}/sql` with `{"question":"How many chunks?"}` or `{"question":"Сколько документов по форматам?"}`. The controlled Russian and English grammar maps counts of documents, chunks, tokens and bytes to fixed SQLAlchemy aggregates over published versions. The response includes the total and the breakdown by format. Unsupported questions return 400. SQL text is never accepted.

## MCP

Run `uv run python -m scripts.mcp_server` from the repository root as an MCP stdio server. Configure the client process with `KNOWLEDGEHUB_API` (defaults to `http://127.0.0.1:8000`), `KNOWLEDGEHUB_WORKSPACE` (one UUID) and `KNOWLEDGEHUB_TOKEN` (a short-lived access token). Use client secret storage. Restart with a fresh token on 401. Remote origins require HTTPS. The `search` and `ask` tools call the authenticated API with its usual budgets and permissions. Only connect trusted clients that may receive excerpts.

## Monitoring

Set distinct `METRICS_TOKEN` and `GRAFANA_PASSWORD` values in your environment. Use the same Compose files for startup and shutdown. For the demo, add the monitoring file last and include `grafana` alongside `api` in the startup command.

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d --build --wait api grafana
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml down
```

Open [the RAG dashboard](http://127.0.0.1:3000/d/knowledgehub-rag) as `admin`. Six panels cover outcomes, stage p95, time to first token, costs, caches and ingestion jobs. In Explore select **KnowledgeHub traces** and service **knowledgehub-api**. Send an ask request and allow for export and the 15-second scrape interval. The local monitoring stack is for inspection and has no long-term retention guarantee. Jaeger and Prometheus have no published ports. For an existing collector, supply its full HTTP trace endpoint through `OTLP_TRACES_ENDPOINT` on the API process.
