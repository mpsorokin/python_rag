# KnowledgeHub AI

KnowledgeHub is a FastAPI service for asking questions about a workspace's documents. Upload a file, search it by meaning or keywords, then ask a question in a private chat or over a streaming HTTP connection.

By default the backend accepts a substantive answer only if it cites at least one passage supplied to the model. **A valid citation ID does not guarantee that the passage supports the claim.** Check the returned excerpt and the original source.

[React and Tailwind client](frontend/README.md) · [Local Orbita setup](orbita/README.md) · [988 documents and retrieval results](docs/orbita-advanced.md) · [RAG v1 and v2 on the same 200 questions](docs/orbita-rag-v2.md) · [Original corpus expansion](docs/orbita-rag.md)

## Architecture

The API authenticates users and checks workspace membership in PostgreSQL. Uploaded files go to S3. Celery workers parse and embed them, then publish each finished version in one transaction. Searches combine pgvector and PostgreSQL full-text results by rank. An optional reranker reorders candidates before generation. Redis carries jobs, caches and rate limits.

[Component, ER and sequence diagrams](docs/architecture.md) · [Decision records](docs/adr/README.md) · [Security](docs/security.md) · [Evaluation](docs/evaluation-report.md) · [Costs](docs/cost.md) · [Search Lab, OCR, MCP and monitoring](docs/search-lab.md) · [Защита и 45 вопросов](docs/defense.md)

## Getting started

Run commands from the repository root with Docker and a recent Docker Compose plugin supporting `!override`. The first build needs internet access to download images, packages and the tokenizer vocabulary.

### Try the demo without API keys

This separate Compose project uses its own volumes, the example environment and only one host port. It leaves the development stack and local `.env` untouched. Run these commands in Bash or PowerShell.

```bash
docker compose --env-file .env.example -p knowledgehub-demo -f docker-compose.yml -f docker-compose.demo.yml up -d --build --wait api
docker compose --env-file .env.example -p knowledgehub-demo -f docker-compose.yml -f docker-compose.demo.yml exec -T api python -m scripts.seed_demo
```

Expect two uploads to reach `ready`, a quoted JWT lifetime of 15 minutes, an `insufficient_context` refusal, a reply naming Pier 7 despite an injected instruction, two outsider 404s and `Demo passed`. Each run creates fresh accounts and a workspace. [Swagger UI](http://127.0.0.1:18082/docs) and [readiness](http://127.0.0.1:18082/health/ready) are on port 18082. For a guided run, replace `exec -T api python -m scripts.seed_demo` with `exec api python -m scripts.seed_demo --step`.

The demo uses real storage, queues and keyword search with [fake providers](app/providers/llm/fake.py). It exercises application behavior. It cannot measure semantic search quality or a live model's resistance to injection. If indexing stalls, inspect `logs worker init` with the same Compose options. Stop the demo with the command below. Add `--volumes` only to discard all demo data.

```bash
docker compose --env-file .env.example -p knowledgehub-demo -f docker-compose.yml -f docker-compose.demo.yml down
```

### Run with cloud providers

For a single-host deployment, follow the [production, upgrade and recovery guide](docs/deployment.md).

```bash
# Only create .env if it does not exist. PowerShell users can use Copy-Item.
cp -n .env.example .env
# Set MINIMAX_API_KEY and OPENAI_API_KEY in .env, or use Voyage as described below.
docker compose up -d --build --wait api
```

The `init` service applies Alembic migrations and creates the S3 bucket before the API and Celery worker start. Compose also starts one `beat` scheduler for recovery and cleanup. If you are updating an existing `.env`, add `JWT_SECRET`. To generate a random value, run `python -c "import secrets; print(secrets.token_urlsafe(48))"`. The example key is rejected in production.

- API documentation: http://localhost:8000/docs
- Dependency status: http://localhost:8000/health/ready

If a port is taken, change `API_PORT`, `POSTGRES_PORT`, `REDIS_PORT` or `S3_PORT` in `.env`. When you change `S3_PORT`, update `S3_ENDPOINT_URL` as well.

### Embeddings

| `EMBEDDING_PROVIDER` | Model | Key in `.env` |
|---|---|---|
| `openai` (default) | [text-embedding-3-small](https://developers.openai.com/api/docs/models/text-embedding-3-small) | `OPENAI_API_KEY` |
| `voyage` | [voyage-4](https://docs.voyageai.com/docs/embeddings) | `VOYAGE_API_KEY` |
| `fake` | Deterministic hashes for offline tests. Only exact text matches are meaningful | None |

**Cloud providers receive document chunks and search queries.** Only upload text approved for that provider. See [data handling](docs/security.md). A MiniMax key cannot be used for either embedding API. Without the selected key, development servers still start, indexing fails at the embedding stage and searches that use vectors return `503`. Production rejects missing keys and `fake`.

Both providers return 1024 coordinates. Each successful API batch records actual tokens, latency and estimated USD cost at list prices in `llm_usage`. Document embeddings can be reused within an indexing task. Redis stores query vectors for 24 hours per workspace, model, dimension and query digest. Reindexing can reuse the same query vector.

### Answer models

`MiniMax-M3.1-Flash` with medium effort handles answers, streaming, query rewriting, reranking and conversation summaries by default. Set `MINIMAX_API_KEY` to enable it. Adjust `LLM_ANSWER_EFFORT` and `LLM_UTILITY_EFFORT` independently. Existing environment values override the defaults. `LLM_ANSWER_MODEL` selects the answer model and `LLM_UTILITY_MODEL` selects the model for the other tasks.

Model IDs, capabilities and list prices live in [`models.toml`](app/providers/llm/models.toml). Set `LLM_ANSWER_MODEL=fake`, `LLM_UTILITY_MODEL=fake` and `LLM_FALLBACK_MODELS=` to work offline. **The models receive the question and the selected document passages.**

`LLM_FALLBACK_MODELS` is empty by default. To enable fallback for answers, list model IDs in order, separated by commas. Only models with a configured API key are eligible, and only for workspaces whose owner [allows that company](docs/security.md#allowed-recipients) in `data_recipients`. Utility calls never switch models.

## First login and workspace

Open [Swagger UI](http://localhost:8000/docs). All paths below are relative to `/api/v1`.

1. Call `POST /auth/register`, then `POST /auth/login` with the same JSON. The password must be 8 to 256 characters long.

   ```json
   {"email": "alice@example.com", "password": "replace-this-demo-password"}
   ```

2. Paste the `access_token` value into **Authorize**. Check your profile with `GET /auth/me`. Outside Swagger, send the `Authorization: Bearer <access_token>` header.
3. Create a workspace with `POST /workspaces` and the body `{"name": "Engineering"}`. The creator gets the `owner` role. Save the `id` from the response.
4. Register a second user. Only a confirmed address can get access. Print a one-time token with `docker compose run --rm --no-deps init python -m scripts.accounts invite bob@example.com`, log in as Bob and send `{"token": "..."}` to `POST /auth/invitations/accept`. Then, as the owner, call `POST /workspaces/{workspace_id}/members` with the body `{"email": "bob@example.com", "role": "member"}`.

### Sessions

An access token is valid for up to 15 minutes. For `POST /auth/refresh` and `POST /auth/logout`, send `{"refresh_token": "..."}`. Each refresh returns a new pair of tokens. The whole chain expires 30 days after login.

Rotation is strict. Reusing an old refresh token revokes the whole chain, including access tokens that were already issued, just like logout does. Other logins of the same user stay active. Clients must coordinate refreshes between tabs: if two tabs send the same refresh token at once, the user has to log in again.

### Permissions and settings

- Every member can see their workspace. For outsiders the API returns `404`. A member without sufficient permissions gets `403`.
- `admin` and `owner` can list and manage members. To change a role or remove a member, use `PATCH` and `DELETE /workspaces/{workspace_id}/members/{user_id}`. The available roles are `viewer`, `member`, `admin` and `owner`.
- With [SMTP configured](.env.example), `POST /workspaces/{workspace_id}/invitations` mails a one-time token instead. It works for people without an account, who send it as `invitation` when they register.
- An `owner` can read who changed access, limits or data with `GET /workspaces/{workspace_id}/audit`.
- Production [closes registration](docs/deployment.md#accounts) and lets the operator block users.
- Only an `owner` can change settings, delete the workspace, and appoint or remove owners. An attempt to demote or remove the last owner returns `409`.
- `PATCH /workspaces/{workspace_id}` accepts partial changes, for example `{"settings":{"chunk_size":256,"chunk_overlap":32}}`. The server validates the result after merging it with the current settings. The overlap must be smaller than the chunk size, and `context_top_k` cannot exceed `retrieval_top_k`. The embedding model and index version are read-only.
- Lists accept `page` and `page_size`. The default is the first page of 20 items, with a maximum of 100 per page. The response contains `items`, `total`, `page` and `page_size`.

## Documents

Upload a file with `POST /workspaces/{workspace_id}/documents` in the `file` form field:

```bash
curl -H "Authorization: Bearer <access_token>" -F file=@guide.pdf \
  http://localhost:8000/api/v1/workspaces/<workspace_id>/documents
```

The API commits the file reference and job, returns `202` and sends the job ID to Celery. A worker extracts the text, splits it into chunks and embeds them. Use `GET /documents/{document_id}/status` to follow the progress and `GET /documents/{document_id}/chunks` to see the published version.

- Upload TXT, Markdown, PDF, DOCX, HTML, CSV, PNG or JPEG up to 25 MB. For scanned PDFs add `?ocr=true`. Images and scans use a separate OCR worker. For CSV, each row carries its column headers. Text files support CP1251, KOI8-R and CP866. See [formats and URL imports](docs/search-lab.md#more-document-formats).
- Uploading the same file to a workspace again returns `409` and the `document_id` of the existing document.
- If processing fails, the `failed` status includes a code and a reason, for example `no_text_layer` for a scan without OCR.
- `member` and above can upload documents, `admin` and `owner` can delete and reindex them, and all members can view them.

### Chunks

Chunking is configured in the workspace settings: `chunk_strategy`, `chunk_size` and `chunk_overlap`. Sizes are measured in `cl100k_base` tokens.

| Strategy | How it splits |
|---|---|
| `structure` (default) | By headings and paragraphs. Code and tables stay whole if they fit within the limit |
| `sliding` | Fixed-size windows that overlap by `chunk_overlap` |
| `fixed` | Fixed-size windows without overlap |

New settings apply to subsequent uploads. To apply them to an existing document, call `POST /documents/{document_id}/reindex`. The previous version stays available until the new one is ready, and remains in place if reindexing fails.

### Job recovery

PostgreSQL owns the final status. A worker claims a job for 60 seconds and renews the lease every 20 seconds. Each write checks the attempt number and lease. The worker limits database transactions to 45 seconds so that a broken connection cannot hold a row lock indefinitely. Once the source has been split, a new attempt reads the stored chunks and embeds only those still missing a compatible vector. A provider call interrupted before its batch commits may be billed again.

Beat requests a scan every 10 seconds. The scanner resends jobs with expired leases, retries that are due and pending uploads that have gone unclaimed for a minute. Temporary provider and storage failures get up to four job attempts with delays of 10, 20 and 40 seconds or a longer provider `Retry-After`. Bad input fails immediately. Redis holds per-attempt progress for an hour. When it is unavailable, the status endpoint shows the latest stage saved in PostgreSQL.

Keep one scheduler running. Inspect processing with `docker compose logs -f worker beat`. After a worker interruption, start it with `docker compose start worker` and poll the existing job. An hourly cleanup removes obsolete chunks and unreferenced upload objects older than one day. Use a dedicated S3 bucket for each deployment.

## Search

Open [Search Lab](http://localhost:8000/search-lab/) on the API host, paste a login access token and pick a workspace. The page keeps the token in memory. Compare two runs of a query, expand chunks and check their positions in both lists. Scores have different scales across search methods. Times include cache effects. Each comparison uses two search requests and may incur provider charges.

All members can adjust Top K. An owner can also override the search stages for one `/retrieve` request with `"options":{"search_mode":"keyword","query_rewriting_enabled":false,"reranking_enabled":false}`. Omitted options inherit the workspace settings. This leaves saved settings, `/search` and `/ask` unchanged.

Any workspace member can send a query to `POST /workspaces/{workspace_id}/search`. The response contains `items` from best to worst, with a one-based rank, score, document and chunk IDs, filename, content and source metadata.

```json
{"query":"How do I renew an access token?","top_k":5,"filters":{"filename":"guide.pdf"}}
```

Omit `filters` to search all current documents. Filters combine with AND and support `document_ids`, `filename`, `section_title`, `page_number` (including a multi-page chunk) and JSON containment via `metadata`. The optional `top_k` ranges from 1 to 100 and defaults to the workspace's `retrieval_top_k`.

### Search stages

Three workspace settings control `/search`, `/retrieve` and `/ask` alike. An `owner` changes them with `PATCH /workspaces/{workspace_id}`.

| Setting | Default | Effect |
|---|---|---|
| `search_mode` | `hybrid` | `vector` compares meaning, `keyword` matches words, `hybrid` runs both at once and merges them |
| `reranking_enabled` | `true` | A model reorders up to 30 candidates by relevance to the question |
| `query_rewriting_enabled` | `false` | A model turns the question into a search query with key terms in Russian and English |

- **Keyword search** uses PostgreSQL full-text search. It matches word forms in Russian and English and exact identifiers such as `ORB-4290`. It looks for chunks with all the words first. If there are none, any word is enough. Quotes and a leading minus work as in web search, but only in the first attempt.
- **Hybrid search** merges both lists with Reciprocal Rank Fusion: each list adds `1 / (60 + rank)` to the chunk's score. Only ranks count, because cosine similarity and `ts_rank` have different scales.
- **Reranking** works on `retrieval_top_k` candidates even if the request asks for fewer. Chunks that the model leaves out follow in their previous order.
- **Rewriting** affects only the search. The reranker and the answer use the original question. Names and codes that the model drops are added back.

If reranking or rewriting fails or exceeds `RERANK_TIMEOUT_SECONDS` or `REWRITE_TIMEOUT_SECONDS`, the search continues without it. The response lists the step in `degraded`, and the result is cached for only 10 seconds. Usage records identify the steps as `rerank` and `rewrite`. When a timeout interrupts generation before usage arrives, the service estimates token counts and marks the record `estimated`.

Send the same request to `POST /workspaces/{workspace_id}/retrieve` for diagnostics: the search mode, `rewritten_query`, the position of each chunk after every stage in `ranks`, stage durations in `timings_ms`, the effective model and the `exact_fallback` flag. The flag means that vector search found fewer chunks than it needed and repeated the query with exact ordering. See the [comparison of search configurations](docs/benchmarks/retrieval.md) and the [pgvector measurements](docs/benchmarks/vector-index.md).

The API checks membership and reads current versions from PostgreSQL before using Redis. Workspace settings and retrieval results expire after five minutes. Publishing or deleting a document increments the index version, so the next search uses a new key. Changes to workspace settings have their own revision. Concurrent requests share a lock per key. A retrieval cache hit reports zero time for rewriting, embedding and reranking. Complete replies from the primary model are cached for ten minutes. The key accounts for the user, workspace, index version, settings, models, prompt version, filters, question, rendered history and ordered passages. A hit reports zero generation tokens. Regeneration and degraded retrieval bypass this cache.

Compose uses Redis database 0 for Celery and 1 for the cache (`REDIS_BROKER_DB` and `REDIS_CACHE_DB`). The server uses `noeviction`. If Redis goes down, searches bypass the cache, readiness reports the outage and new indexing jobs wait in PostgreSQL for recovery.

### Upgrading an existing workspace

Migration `0005` adds the keyword index to existing chunks. It rewrites the chunk table and blocks searches until it ends. No reindexing is needed.

Migration `0003` preserves older chunks. They remain readable with `searchable=false` until reindexed. To backfill them or change providers, configure the target provider and key in `.env`, wait for active jobs to finish and run this command for each workspace with the updated image and schema.

```bash
docker compose run --rm --no-deps api python -m scripts.reindex_workspace <workspace_id>
docker compose up -d --wait api
```

The operator command reads published files from storage, reuses their chunk settings and may incur API charges. It stages new versions, then updates every pointer, the model and the index version in one transaction. Failure leaves the previous versions in place. A running API configured for a different model returns `409 embedding_model_mismatch` on vector and hybrid search. Restart it with the matching configuration. For a single document on the same model, use `POST /documents/{document_id}/reindex` instead.

## Questions and answers

Any workspace member can ask a question with `POST /workspaces/{workspace_id}/ask`. The optional `filters` work as in search.

```json
{"question": "How long is an access token valid?"}
```

```json
{
  "answer": "An access token is valid for 15 minutes [1].",
  "status": "answered",
  "sources": [
    {
      "source_id": 1,
      "document_id": "…",
      "filename": "authentication.md",
      "section": "Orbita Authentication Service > Access tokens",
      "page": null,
      "chunk_id": "…",
      "excerpt": "Access tokens are JWTs signed with EdDSA. An access token is valid for 15 minutes…"
    }
  ],
  "degraded": [],
  "usage": {"input_tokens": 1850, "output_tokens": 210},
  "latency_ms": 2740
}
```

| `status` | Meaning |
|---|---|
| `answered` | `sources` lists the passages cited in the text. Numbers can have gaps |
| `insufficient_context` | Nothing was found, the passages do not contain the answer, or the model cited no real source. `sources` is empty |
| `incomplete` | The answer hit the output limit and stops early |

Citations of passages that were not in the context are removed. This proves that a cited passage exists and was shown to the model, not that it supports the statement. With `citations_required` turned off in the workspace settings, answers without citations are returned too. `usage` covers only the answer itself, not reranking or rewriting.

One request uses up to 16,000 tokens: 1,000 for instructions, 3,000 for history, 8,000 for documents, 1,000 for the question and 3,000 for the answer. Reasoning has a separate reserve. Change the limits with the `TOKEN_BUDGET__*` variables. Questions above their limit return `422 question_too_long` before generation.

### Private conversations

For an existing development database, run `uv run alembic upgrade head`. Every workspace member can create chats. Only their author with active membership can read or change them. Other users receive `404`, including workspace owners.

| Request under `/api/v1` | Action |
|---|---|
| `POST /workspaces/{id}/conversations` | Create a chat with an optional `{"title":"Sign-in"}` |
| `GET /workspaces/{id}/conversations` | List your chats |
| `PATCH /conversations/{id}` | Rename with `{"title":"Tokens"}` |
| `GET /conversations/{id}/messages` | Read messages, variants, citations and feedback. Both lists accept `page` and `page_size` |
| `POST /conversations/{id}/messages` | Send the same JSON as `/ask`. The response also contains `message_id` |
| `POST /messages/{id}/regenerate` | Generate a new variant of an assistant reply with the original question and filters |
| `POST /messages/{id}/feedback` | Set or replace a vote with `{"rating":1,"comment":"Helpful"}`. Use `1` or `-1`. The comment is optional |
| `DELETE /conversations/{id}` | Delete the chat, its messages, source snapshots and feedback |

Variants share a position. The latest successful variant enters the next prompt. The model sees up to `CHAT_HISTORY_MESSAGES` recent messages (default 10) and a background summary of earlier turns. History and documents share their combined allowance. Oldest history drops first, then lower-ranked passages. With history available, the utility model resolves follow-ups and rewrites the question in one step, even when standalone rewriting is disabled. The reranker uses this standalone query. The answer model sees the original question.

**Deleting or reindexing a document preserves earlier quotations in chat history.** A citation keeps the filename, section, page and excerpt. Its chunk and document IDs become null when those rows disappear.

### Streaming a reply

Use `POST /workspaces/{id}/ask/stream` for one question or `POST /conversations/{id}/messages/stream` for a stored turn. Both accept the same body as `/ask`. In a browser use `fetch` with a streaming response reader. Native `EventSource` only supports GET.

```bash
curl -N -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"question":"How long does it last?"}' \
  "http://localhost:8000/api/v1/conversations/$CHAT_ID/messages/stream"
```

Read blank-line-separated SSE events. Ignore heartbeat comments starting with `:`. Each `data` line holds a JSON object.

1. `retrieval_started` opens the stream.
2. `sources` gives the number of candidate passages in `count`.
3. Append each `token.text` to a provisional answer.
4. Replace it with `completed.answer` after verification. Use the final `status`, `sources`, `usage` and `message_id`. One-off questions have a transient ID.
5. An `error` event ends a failed stream with a safe code and message. A disconnect stops generation and marks a pending chat reply `cancelled`. Failed and cancelled replies stay out of subsequent prompts.

See the [comparison of answer models](docs/benchmarks/answer-models.md).

## Evaluation

### Results and limitations

[Beacon v1](docs/evaluation-report.md) has 100 bilingual questions. On the 60 development questions, **keyword retrieval with no reranking or rewriting** and MiniMax-M3.1-Flash at medium effort produced the following results. This differs from the default hybrid service.

| Metric | Observed | Target |
|---|---:|---:|
| Recall@5 on 47 answerable questions | 87.94% | ≥80% |
| Faithfulness on 46 judged answers | 93.48% | ≥90% |
| Citation accuracy | **93.48%** | ≥95% |
| Correct answer-or-refuse decisions | 57/60 (95%) | ≥90% |
| First visible token / complete answer, p95 | 2.948 / 3.122 s | ≤3 / ≤15 s |

The [540-search rerun](benchmarks/2027-01-02/104635-keyword-aaaa06c2.md) reproduced the earlier retrieval scores. Recall@5 fell to 69.4% on multi-document questions. The same model family generated and judged answers. Human calibration and the live A–D comparison remain open. The 40 held-out questions are untouched.

The [load tests](docs/benchmarks/performance.md) also missed two targets. Hybrid p95 reached **846–915 ms** on 100,000 chunks with precomputed query vectors (target 500 ms). In a separate 12-question live keyword run with reranking, first-token p95 was **4.02 s** (target 3 s). The 20-user concurrency test used a stub.

The medium keyword run cost **$0.158 per 1,000 questions** excluding judging. See the [A–D cost forecast](docs/cost.md) for a fixed-token scenario. Live A–D prices and quality require a real embedding key. Provider outages, quota limits and document language can affect results.

On a separate 25-question [mini experiment](docs/search-lab.md#paired-keyword-experiment), bilingual multi-query improved keyword Recall@5 from 0.72 to 1.00. It remains opt-in.

### Run an experiment

See the [benchmark history](benchmarks/README.md) for dated model comparisons, costs and replay configurations. Run `uv run python -m scripts.evaluation_report evaluation.json` without `--output` to archive a report and its configuration in the root `benchmarks/` folder.

The [v1 report](docs/evaluation-report.md) covers a fictional bilingual corpus of ten documents and 100 questions. Run the offline search experiment from a [development checkout](#development) with local PostgreSQL running, the tokenizer cached and the same database privileges as integration tests.

```bash
uv run python -m scripts.evaluate --temporary --config datasets/eval/v1/keyword.json
uv run python -m scripts.evaluation_report evaluation.json --output summary.md
```

The first command creates and drops a disposable database. It makes no provider calls. The [full recorded configuration](benchmarks/2027-01-02/104635-keyword-aaaa06c2.json) can replace the short preset for strict replay on the same source tree.

| Suite | Split | Work |
|---|---|---|
| `keyword` | dev | Nine PostgreSQL full-text retrieval settings, no model calls |
| `keyword-smoke`, `keyword-dev` | dev | Five or 60 questions with full-text retrieval, streamed answers and judging. Requires only the configured LLM keys |
| `smoke` | dev | Five questions with D |
| `sweep` | dev | Nine hybrid retrieval settings, changing one setting per row |
| `dev` | dev | A–D on 60 questions |
| `test` | held out | A–D on 40 questions, three repetitions each, real providers only |

**Live runs consume quota and can incur charges.** The default answer and utility model is MiniMax-M3.1-Flash with medium effort. The utility model also judges answers. Use an appropriate pay-as-you-go key for batch evaluation. Vector runs additionally require an OpenAI or Voyage embedding key. Application caches and fallback models are disabled. The provider may still bill cached input at its own rate.

For durable runs apply migrations through `head`, start Redis and use an existing workspace. The CLI runs inline. In containers, set `GIT_COMMIT` to the build revision before starting Compose. Without Git metadata the commit field is `unknown`. Each configuration also includes a source digest. The following commands illustrate a billed smoke run with a USD 0.05 ceiling, resumption and replay of the saved settings.

```bash
uv run alembic upgrade head
uv run python -m scripts.evaluate --workspace "$WORKSPACE_ID" --suite smoke --budget-usd 0.05 --output smoke.json
uv run python -m scripts.evaluate --resume "$RUN_ID" --output resumed.json
uv run python -m scripts.evaluate --workspace "$WORKSPACE_ID" --config smoke.json --output replay.json
```

Use `--export "$RUN_ID"` to read results without executing any questions. All three keyword suites also support `--temporary` in a development checkout. Only the JSON export survives a temporary run. The server and CLI create an isolated index for the bundled corpus. They never search the selected workspace's files. The workspace owns the report and usage records.

Admins and owners can submit `POST /api/v1/workspaces/{workspace_id}/evaluations` with `{"suite":"keyword","budget_usd":"0.01"}`. The API returns 202 and a run ID. Any member can use `GET /api/v1/evaluations/{run_id}` to read the configuration, status, spend and individual results. Workers commit after each question. Beat requeues interrupted jobs after the five-minute lease expires. Use the CLI to resume a failed run after fixing the cause. A budget stop is terminal.

Each run processes one question at a time. Every LLM call, including retries, waits for the limit of the MiniMax account that evaluation shares with the API (`MINIMAX_RPM`), and questions from users go first. The budget of a run must fit into the remaining spending limit of its workspace. Before billed calls the runner reserves an estimated upper bound using input bytes, framing and the maximum output allowance. Returned usage replaces the estimate. Calls interrupted before usage arrives can leave a reservation. The ceiling applies to local estimates, not the provider invoice. Query costs exclude the judge and index build. The run total includes both.

For calibration export a blinded sample of 20 distinct dev answers. A reviewer fills in `human.faithful`, `human.relevant` and `human.supported_ids` in each JSONL record. Preserve the IDs and answer text.

```bash
uv run python -m scripts.evaluation_report dev.json --output dev.md --review review.jsonl
uv run python -m scripts.evaluation_report dev.json --output reviewed.md --labels review.jsonl
```

To compare completed exports with identical questions, corpus and retrieval variants, add `--baseline previous.json` for each baseline. The script pairs observations by question ID. For the [MiniMax comparison](benchmarks/README.md), each run used `--temporary --suite keyword-dev --budget-usd 0.05`. Set both effort variables to the same level for each run (`low`, `medium` or `high`).

## Limits, spending and metrics

Requests are limited by IP, email, user and workspace. A rejected request gets 429 with `Retry-After`. Each workspace also has quotas for documents, storage, parallel answers and spending. The defaults are in `.env.example`, and the full list with the behavior during a Redis outage is in [docs/security.md](docs/security.md#limits).

| Method and path | What it returns |
|---|---|
| `GET /api/v1/workspaces/{id}/usage?from&to` | Calls, tokens and cost by day, model and operation, with the state of the daily and monthly limits |
| `GET /api/v1/workspaces/{id}/analytics?from&to` | Latency by day, model and operation, chat replies by status, feedback and storage |
| `GET /metrics` | Prometheus metrics of the API. Needs `METRICS_TOKEN` and must not be reachable from outside |

Both reports are for owners and admins and cover up to 92 days in UTC. Owners can lower the spending limits in the workspace settings:

```json
{"settings": {"daily_budget_usd": 1, "monthly_budget_usd": 10, "budget_action": "cheaper_model"}}
```

After this limit `reject` returns 402 `budget_exceeded`. `cheaper_model` continues with `LLM_BUDGET_MODEL` until the limit of the platform. Without that variable it also rejects.

Each call to the answer pipeline ends with one `rag_pipeline_completed` log record: the duration of every stage, retrieved and selected chunks, tokens and status. In Prometheus the same stages show where the time goes:

```promql
histogram_quantile(0.95, sum by (stage, le) (rate(rag_stage_duration_seconds_bucket[5m])))
```

Measured latencies and limits under load are in [docs/benchmarks/performance.md](docs/benchmarks/performance.md).

**The default `MINIMAX_RPM=100` is half of the documented account limit**, because an M Plan key may allow less: in one test about 45 requests within 20 seconds led to a rejection. With reranking on, 100 calls are about 50 questions per minute. Lower the value if `llm_provider_failed` with `llm_rate_limited` appears in the log.

## Development

If you started with the standalone demo, create a local `.env` from `.env.example` for host development. Use the [cloud settings](#run-with-cloud-providers) or set `EMBEDDING_PROVIDER=fake`, `LLM_ANSWER_MODEL=fake`, `LLM_UTILITY_MODEL=fake` and an empty `LLM_FALLBACK_MODELS` for local tests.

[uv](https://docs.astral.sh/uv/) is required. It installs Python 3.12 automatically.

```bash
uv sync
docker compose up -d --wait postgres redis s3
uv run alembic upgrade head
uv run python -m scripts.init_storage
docker compose up -d --build --wait worker ocr beat
uv run uvicorn app.main:create_app --factory --reload
```

Rebuild the worker after changing ingestion code. For local debugging on Windows, stop the Compose worker and run `uv run celery -A app.workers.celery_app:app worker --pool=solo -l INFO`. The normal prefork worker runs in Docker.

Run the checks locally before pushing. CI runs linting, type checks, the security scan and a [keyword regression replay](docs/search-lab.md#paired-keyword-experiment). Full tests, migration checks, coverage thresholds and the [production rehearsal](docs/deployment.md#offline-rehearsal) are local checks. One command runs all of them and [prepares a release](docs/deployment.md#prepare-a-release).

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"  # Once per cache
uv run alembic upgrade head && uv run alembic check
uv run pytest                        # Requires PostgreSQL, Redis and S3
uv run pytest -m "not integration"   # Runs without external services
uv run pytest --cov
uv run coverage report --include='app/modules/*' --fail-under=80
uv run coverage report --include='app/rag/*' --fail-under=80
uv run python -m scripts.quick_eval  # Compares search configurations, calls the embedding API and MiniMax
uv run python -m benchmarks.llm_models --rpm 20  # Calls the configured answer model
uv run pre-commit install            # Run checks before each commit
```

Integration tests create a separate temporary database and apply migrations once per run. They need the `CREATEDB` privilege and permission to install `vector`, both available in the local Compose setup. Regular tests roll back their transaction after each scenario. Tests of concurrent requests need independent transactions, so they run on disposable copies of the test database.

Run pytest from the host with local services on loopback. The suite limits socket connections to loopback and blocks external HTTP requests through both model SDK transports. Download the tokenizer vocabulary before the first run. The live E2E test starts Uvicorn on an ephemeral port and a Celery worker on a private Redis queue. The production rehearsal also checks a prefork worker, shutdown during streaming and a restore to fresh volumes.

The **Paid evaluation** workflow runs only by manual dispatch on `main` with explicit confirmation. Configure the `evaluation` environment with `MINIMAX_API_KEY` and, for vector suites, `OPENAI_API_KEY`. Choose a suite and a USD ceiling within the workspace budget. The workflow retains the JSON export and any generated summary for seven days.
