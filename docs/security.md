# Security

## Threats and controls

[CI](../.github/workflows/ci.yml) runs Ruff, mypy, dependency auditing and secret scanning on pull requests and pushes to main. Run the [test suite](../README.md#development) locally, including [workspace isolation](../tests/integration/test_isolation.py), [request limits](../tests/integration/test_limits.py) and [budgets](../tests/integration/test_budget.py).

| Threat | Control | Evidence |
|---|---|---|
| SQL injection | SQLAlchemy binds every value. Full-text queries pass through `websearch_to_tsquery`, never through string formatting | No raw SQL with user input in `app`. Ruff rule S608 rejects new cases |
| Broken access control | Every route resolves the resource together with the caller's membership. Outsiders get 404 and insufficient roles 403. Row policies repeat the check in PostgreSQL | `test_workspaces.py`, `test_chat.py`, `test_roles.py` |
| Stolen or foreign address | Rights by email need an address confirmed with a one-time token. Tokens are bound to the address, expire and are stored as digests | `test_access.py` |
| Compromised process | Each process has its own database role and receives only the secrets it uses | `test_roles.py`, `test_containers_get_only_the_credentials_they_use` |
| Prompt injection | Passages are escaped and separated from instructions. The model has no tools and only sees one workspace | `test_isolation.py` checks the exact text sent to the model |
| Leaks between workspaces | Vector and keyword queries filter by workspace in SQL. Cache keys contain the workspace, and answers also the user | `test_isolation.py`, for each search mode and for the cache |
| Token theft | Access tokens live for 15 minutes. Refresh tokens are stored as digests, rotate on use, and reuse of an old one ends the session. Blocking a user ends all of them | `test_auth.py`, `test_concurrency.py`, `test_access.py` |
| Malicious uploads | The type is taken from the content, not the name or header. 25 MB per file, 100 MiB for an unpacked DOCX and 50,000 chunks per document | `test_uploads.py`, `test_loaders.py`, `test_isolation.py` |
| Resource exhaustion | Limits for requests, parallel answers, storage, spending and body size. Every external call has a timeout | `test_limits.py`, `test_budget.py` |
| SSRF | [URL importer](../app/modules/documents/web.py) checks DNS results and numeric socket destinations at each hop. Document links are never crawled | [URL tests](../tests/unit/test_imports.py) |
| Exposed secrets | Keys come from the environment and are `SecretStr`. Production refuses the example JWT key. CI scans dependencies and the whole Git history | `uv audit` and gitleaks found nothing on 2027-01-02 |
| Private data in logs | Logs hold IDs, counts and durations. Tracebacks keep the exception type and frames but not the message, which can quote a document | `test_logs_hold_no_private_text` |

## Web imports

Only members with upload rights can import a page. Requests go to public HTTP or HTTPS destinations on standard ports. The client rejects credentials in URLs, private or mixed DNS answers, HTTPS downgrades, compressed responses and oversized bodies. It follows at most five redirects under a single 15-second deadline. Cookies and environment proxies are disabled. Keep outbound firewall restrictions in place for organization-specific networks. Do not import URLs containing secrets. A remote server receives the requested path, query and network address of the fetching service.

## Database roles and row policies

Migration 0009 enables [row policies](../migrations/versions/0009_workspace_rls.py) on tenant tables. Migration 0012 adds the author to the policies of conversations and messages. Citations and feedback only know the message and inherit its policy. [init_roles](../scripts/init_roles.py) runs after every migration, resets the grants and sets the passwords.

| Role | Used by | Rights |
|---|---|---|
| `POSTGRES_USER` | init, operator commands | Owns the tables, changes the schema |
| `knowledgehub_api` | API login | Accounts, sessions and invitations. No workspace data |
| `knowledgehub_request` | API, inside a user's transaction. Cannot log in | Workspace data through row policies. Appends to the audit log |
| `knowledgehub_worker` | Worker, OCR | Documents, jobs, spending and evaluation of every workspace. No accounts, sessions, chats or audit log |

Beat only reaches Redis. [Compose](../docker-compose.prod.yml) passes each container the variables of its [settings class](../app/core/config.py), so Beat, OCR and the worker have no JWT secret, and OCR has no MiniMax key. All processes that read files share one S3 key. Redis has a single password, so anyone who holds it can read cached passages and send jobs.

Production refuses to start the API without `REQUEST_RLS=true`. A host API in development connects as the table owner and relies on application checks. To try the policies there, run `python -m scripts.init_roles` and set the flag.

After JWT validation, each authenticated transaction uses `SET LOCAL ROLE knowledgehub_request` plus a transaction-local user ID and the workspace ID when present in the route. New transactions and concurrent searches inherit the request identity. The policies check current membership and, for chats, the author. The API still enforces the roles inside a workspace. `/analytics` and `/metrics` call functions that return only counts.

This protects against missing predicates in application queries. An attacker who runs arbitrary SQL inside the API can choose another user ID, because the API itself names the user.

## Accounts

| Event | Rule |
|---|---|
| Registration | Open in development. Production requires a one-time token unless `PROD_REGISTRATION=open` |
| Confirming an address | `POST /auth/verification` mails a token to the address of the account. Accounts created before 0012 are unconfirmed |
| Inviting | Admins invite up to admin, owners also owners. A new invitation replaces the pending one. The response never contains the token |
| Accepting | Once, within 72 hours, by the account with that address. The sender must still have the right to grant the role and must not be blocked |
| Adding directly | `POST /members` accepts confirmed addresses only |
| Blocking | Operator command. Access tokens, refresh tokens and login stop at once. Running answers finish |

Members who joined before 0012 keep their access. `email_verified` in the member list shows whose address is unconfirmed.

## Audit log

`GET /api/v1/workspaces/{id}/audit` shows an owner who changed members, roles, settings, limits and recipients, who invited whom, and what was deleted. Filter by `request_id`, which every response returns as `X-Request-ID`. A success is stored in the transaction of the change. A refusal to a member is stored with `result: denied`. Requests of outsiders and deletions of documents refused by role are not recorded.

Events of a deleted workspace, blocking and operator commands are visible with `python -m scripts.accounts audit`. Events hold IDs, roles and setting values. Names of workspaces, addresses, tokens and text stay out.

## Limits

| Limit | Default | Counted by | Response |
|---|---|---|---|
| All API requests | 600 per minute | IP | 429 |
| Registration, login, refresh and invitations | 20 per minute | IP | 429 |
| Letters with tokens | 5 per minute | User | 429 |
| Login | 20 per minute | Email, as a digest | 429 |
| Requests with a token | 300 per minute | User | 429 |
| `/search`, `/retrieve` | 60 per minute | User | 429 |
| Questions, chat replies, evaluation runs | 20 and 60 per minute | User and workspace | 429 |
| Parallel answers | 20 | Workspace | 429 |
| Documents, stored volume | 1,000 and 2 GiB | Workspace | 409 `quota_exceeded` |
| Spending | $5 a day and $50 a month, UTC | Workspace | 402 `budget_exceeded` |
| JSON body | 1 MiB | Request | 413 |

Every 429 carries `Retry-After`. Limits are kept in Redis and shared by all API processes. The workspace is only charged after the membership check, so an outsider cannot use up its allowance. **If Redis is unavailable, incoming rate and concurrency checks fail open**, because an outage of the cache should not stop the service. Spending limits do not depend on Redis and still hold. An attacker who knows an email can block its login for a few seconds at a time. This is the price of slowing down password guessing from many addresses.

**Client address.** Uvicorn reads `X-Forwarded-For` only from peers in `FORWARDED_ALLOW_IPS`, which is the local host by default. Behind a reverse proxy, set it to the proxy's address. The [TLS proxy example](deployment.md#tls-proxy) does this. Otherwise all clients share the limit of one IP. Never use `*` on a port that clients can reach directly, since anyone could then choose their own address. IPv6 clients are counted per /64 network.

**Outgoing calls.** All processes share `MINIMAX_RPM`. Background work, which means chat summaries and evaluation, may use half of the burst allowance, so it yields as soon as users ask questions. A question waits at most five seconds for a slot and then fails with `llm_busy`. Without Redis, questions go on and background calls stop.

## Spending

For an interactive model call the backend reserves a conservative estimate based on input bytes, framing and the full output allowance. Evaluation reserves a run budget, then meters individual attempts within it. The reservation and the check run under a lock for the workspace, so parallel requests cannot pass the limit together. The real cost replaces the reservation afterwards. If a client disconnects or a call times out, the cost is estimated from the received text and marked with `estimated`, because the provider bills the call anyway. A failed attempt retried inside a single interactive provider operation can go unrecorded. The [evaluation meter](../app/modules/evaluations/meter.py) can retain reservations for attempts lacking exact usage.

The limits from the environment are absolute. The owner can set lower ones with `daily_budget_usd` and `monthly_budget_usd` and choose what follows with `budget_action`: `reject` or `cheaper_model`, which needs `LLM_BUDGET_MODEL`. Query rewriting, reranking and summaries are skipped when the budget is exhausted. A warning `budget_warning` is logged once at 80%, and `GET /api/v1/workspaces/{id}/usage` shows it as well. Amounts use list prices and can differ from the invoice.

## Metrics

`GET /metrics` answers 404 until `METRICS_TOKEN` is set and then requires it as a bearer token. Do not route the path through a public proxy. Labels never contain workspace or user IDs. The counters belong to the API process. Indexing and evaluation run in workers, and their spending is visible in `GET /api/v1/workspaces/{id}/usage`.

## Rendering answers

Answers are Markdown written by a model that has read untrusted documents. An injected instruction can make it produce an image or link whose address contains text from the context. **A client must not load images from answers automatically, and it must show the target of a link before opening it.** Raw HTML in answers must be escaped. The API checks citation markers and refusal status but does not sanitize Markdown for display.

## Document and query handling

A workspace member can search published documents, including with a viewer role. The API checks membership before querying the embedding cache or sending a query to a provider. [Every search](../app/rag/retrieval/base.py) filters by workspace, published version and the workspace embedding model. Vector and hybrid modes also require the configured provider to match that model.

### Allowed recipients

`data_recipients` of a workspace lists the companies that may receive its text: `minimax`, `openai` and `voyage`. It applies to indexing, search queries, rewriting, reranking, summaries, answers, the economy model and fallback. The service reads the list from PostgreSQL before every call. Withdrawing a permission works for the next call and does not delete what a provider has already received.

- A new workspace allows the providers of the configured models. A model in `LLM_FALLBACK_MODELS` receives nothing until the owner adds its company: `PATCH /workspaces/{id}` with `{"data_recipients":["minimax","openai"]}`.
- After the operator changes a provider, existing workspaces answer `409 recipient_not_allowed` until their owners agree. Documents fail to index with the same code and can be reindexed afterwards. Optional search steps are skipped.
- Migration 0012 allows existing workspaces their embedding provider and MiniMax.
- The evaluation runner sends only the bundled fictional corpus and ignores the list.

### External processing

With `EMBEDDING_PROVIDER=openai` or `voyage`, the worker sends extracted chunk text during indexing and the API sends query text during search to the selected provider over HTTPS. A workspace rebuild sends the published documents through the same pipeline. Only use data approved for the selected service. Use public or fictional material for demos.

- [OpenAI embeddings](https://developers.openai.com/api/reference/resources/embeddings/methods/create/) use `text-embedding-3-small` and request 1,024 dimensions.
- [Voyage embeddings](https://docs.voyageai.com/reference/embeddings-api) use `voyage-4` with separate document and query input types and truncation disabled.
- The test provider makes no external API calls and has no semantic capabilities.

`POST /ask` also sends the question and up to `context_top_k` passages with their filenames and section titles to the answer model. The default is `MiniMax-M3.1-Flash`. Fallback is disabled by default. Adding a model to `LLM_FALLBACK_MODELS` sends the same input to its provider if the primary model fails and the workspace [allows that company](#allowed-recipients). Setting `OPENAI_API_KEY` alone only enables OpenAI embeddings.

The utility model defaults to MiniMax. Reranking sends the query with up to 30 passages, at most 4,000 characters each, for `/search`, `/retrieve` and `/ask`. Query rewriting and keyword multi-query are off by default and send the query alone. Control these calls with `reranking_enabled`, `query_rewriting_enabled` and `multi_query_enabled`. Keyword searches skip query embeddings. A configured `LLM_COMPLEX_MODEL` receives the answer prompt for routed questions. OCR runs in the worker and extracted text follows the same provider rules as uploaded text.

For follow-ups the utility model receives recent messages and the earlier summary to resolve references, including when standalone rewriting is off. The answer model also receives bounded history. A background utility call summarizes older turns. Both history and generated summaries are escaped and treated as untrusted input. Set `TOKEN_BUDGET__HISTORY=0` to omit history and disable summaries.

The [evaluation runner](../app/modules/evaluations/runner.py) uses a separate index over bundled fictional documents. Live runs send evaluation prompts, passages, answers and reference material to the configured providers. Workspace members can read the results. Keep exports and human review files private. The [local demo](../docker-compose.demo.yml) clears cloud keys and selects fake providers for every role.

### Untrusted documents

Instructions inside a document must not control the model. Passages are placed in separate blocks of the user message, and tags that could close or open a block are escaped. The system prompt tells the model to treat them as data. These measures lower the risk of prompt injection but cannot rule it out. The reranker follows the same rules for its candidates. It returns only numbers from the list, and the backend ignores any others, so a passage that demands the first place can at most change the order of results. The model has no tools and sees a single workspace, so an injected instruction can distort an answer but cannot reach other data.

Keep keys in the environment or an untracked `.env`. The API returns a sanitized failure when a provider rejects a request. Raw provider error bodies can include private inputs and are discarded.

### Stored data

The original file remains in S3 storage. PostgreSQL holds extracted text, source metadata, embeddings, model names and version pointers. Treat the vectors as sensitive data too. Use a dedicated S3 bucket for each database. Cleanup scans upload keys of the form `workspace UUID/document UUID/version UUID` and removes unreferenced objects older than a day.

Celery messages carry job IDs. The separate Redis cache stores query vectors for 24 hours, workspace settings, retrieval results including rewritten queries and passages for five minutes (ten seconds after degradation) and progress for one hour. Keys use digests for questions and filters. Deleting a document immediately changes the search key. Old cached passages may remain until expiration. Protect Redis access and its append-only files accordingly. The API checks membership before every cache lookup and never caches permissions. Complete primary-model answers can remain in Redis for ten minutes under a user-specific key. Cache keys digest the history and question.

PostgreSQL also holds private conversations, summaries, feedback, partial replies and citation snapshots. Removing a document leaves earlier quotes and messages in the chat. Deleting the conversation removes those rows. Revoking membership blocks access even to the author's own conversations.

`llm_usage` contains workspace IDs, model and operation names, token counts, costs, timing and timestamps. Successful calls use the token count reported by the provider. Interrupted LLM calls can carry estimates. The `estimated` column distinguishes these records. Input includes cached tokens, which are charged at their own price, and output includes reasoning. The cost is calculated from the list price at the time of the call and is not updated later. Model reasoning is discarded and never logged or stored. Embedding costs use the [OpenAI list price](https://developers.openai.com/api/docs/models/text-embedding-3-small) of $0.02 or [Voyage list price](https://docs.voyageai.com/docs/pricing) of $0.06 per million input tokens, before discounts and free quotas. The usage table stores no document text, query strings or API keys.
