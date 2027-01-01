# KnowledgeHub AI

A question answering service for corporate documentation: users upload documents to their workspace and get answers with links to the sources.

Users can register, manage workspace access, upload documents and search their contents by meaning. Answer generation is still in development.

## Getting started

Docker is required.

```bash
cp .env.example .env
# Configure one embedding provider in .env before indexing documents.
docker compose up -d --build --wait api
```

The `init` service applies Alembic migrations and creates the S3 bucket before the API starts. If you are updating an existing `.env`, add `JWT_SECRET`. To generate a random value, run `python -c "import secrets; print(secrets.token_urlsafe(48))"`. The example key is rejected in production.

- API documentation: http://localhost:8000/docs
- Dependency status: http://localhost:8000/health/ready

If a port is taken, change `API_PORT`, `POSTGRES_PORT`, `REDIS_PORT` or `S3_PORT` in `.env`. When you change `S3_PORT`, update `S3_ENDPOINT_URL` as well.

### Embeddings

| `EMBEDDING_PROVIDER` | Model | Key in `.env` |
|---|---|---|
| `openai` (default) | [text-embedding-3-small](https://developers.openai.com/api/docs/models/text-embedding-3-small) | `OPENAI_API_KEY` |
| `voyage` | [voyage-4](https://docs.voyageai.com/docs/embeddings) | `VOYAGE_API_KEY` |
| `fake` | Deterministic hashes for offline tests. Only exact text matches are meaningful | None |

**Cloud providers receive document chunks and search queries.** Only upload text approved for that provider. See [data handling](docs/security.md). A MiniMax key cannot be used for either embedding API. Without the selected key, development servers still start, indexing fails at the embedding stage and searches return `503`. Production rejects missing keys and `fake`.

Both providers return 1024 coordinates. Each successful API batch records actual tokens, latency and estimated USD cost at list prices in `llm_usage`. The process caches up to 512 embeddings for 24 hours, separated by workspace, model and input type. Query keys also include the index version. Cached results and test hashes incur no provider calls.

## First login and workspace

Open [Swagger UI](http://localhost:8000/docs). All paths below are relative to `/api/v1`.

1. Call `POST /auth/register`, then `POST /auth/login` with the same JSON. The password must be 8 to 256 characters long.

   ```json
   {"email": "alice@example.com", "password": "replace-this-demo-password"}
   ```

2. Paste the `access_token` value into **Authorize**. Check your profile with `GET /auth/me`. Outside Swagger, send the `Authorization: Bearer <access_token>` header.
3. Create a workspace with `POST /workspaces` and the body `{"name": "Engineering"}`. The creator gets the `owner` role. Save the `id` from the response.
4. Register a second user. Call `POST /workspaces/{workspace_id}/members` with the body `{"email": "bob@example.com", "role": "member"}`. A registered user gets access immediately. No email invitations are sent.

### Sessions

An access token is valid for up to 15 minutes. For `POST /auth/refresh` and `POST /auth/logout`, send `{"refresh_token": "..."}`. Each refresh returns a new pair of tokens. The whole chain expires 30 days after login.

Rotation is strict. Reusing an old refresh token revokes the whole chain, including access tokens that were already issued, just like logout does. Other logins of the same user stay active. Clients must coordinate refreshes between tabs: if two tabs send the same refresh token at once, the user has to log in again.

### Permissions and settings

- Every member can see their workspace. For outsiders the API returns `404`. A member without sufficient permissions gets `403`.
- `admin` and `owner` can list and manage members. To change a role or remove a member, use `PATCH` and `DELETE /workspaces/{workspace_id}/members/{user_id}`. The available roles are `viewer`, `member`, `admin` and `owner`.
- Only an `owner` can change settings, delete the workspace, and appoint or remove owners. An attempt to demote or remove the last owner returns `409`.
- `PATCH /workspaces/{workspace_id}` accepts partial changes, for example `{"settings":{"chunk_size":256,"chunk_overlap":32}}`. The server validates the result after merging it with the current settings. The overlap must be smaller than the chunk size, and `context_top_k` cannot exceed `retrieval_top_k`. The embedding model and index version are read-only.
- Lists accept `page` and `page_size`. The default is the first page of 20 items, with a maximum of 100 per page. The response contains `items`, `total`, `page` and `page_size`.

## Documents

Upload a file with `POST /workspaces/{workspace_id}/documents` in the `file` form field:

```bash
curl -H "Authorization: Bearer <access_token>" -F file=@guide.pdf \
  http://localhost:8000/api/v1/workspaces/<workspace_id>/documents
```

The API responds with `202` right away, then extracts the text, splits it into chunks and embeds them in the background. Use `GET /documents/{document_id}/status` to follow the progress and `GET /documents/{document_id}/chunks` to see the published version.

- Supported formats are TXT, Markdown, PDF with a text layer, DOCX and HTML, up to 25 MB. The content must match the extension, otherwise the response is `415`. For older text files, the CP1251, KOI8-R and CP866 encodings are detected.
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

Processing currently runs inside the API process, so a restart interrupts unfinished jobs. The affected document stays in an intermediate status and has to be reindexed.

## Vector search

Any workspace member can send a query to `POST /workspaces/{workspace_id}/search`. The response contains `items` sorted by cosine similarity, with a one-based rank, score, document and chunk IDs, filename, content and source metadata.

```json
{"query":"How do I renew an access token?","top_k":5,"filters":{"filename":"guide.pdf"}}
```

Omit `filters` to search all current documents. Filters combine with AND and support `document_ids`, `filename`, `section_title`, `page_number` (including a multi-page chunk) and JSON containment via `metadata`. The optional `top_k` ranges from 1 to 100 and defaults to the workspace's `retrieval_top_k`. Both endpoints currently use vector search regardless of the future hybrid search setting.

Send the same request to `POST /workspaces/{workspace_id}/retrieve` for the effective model, `top_k`, stage durations in `timings_ms` and the `exact_fallback` flag. If filtering yields fewer than `top_k` rows, the retriever repeats the query with exact ordering over eligible chunks. See the [pgvector measurements and query plans](docs/benchmarks/vector-index.md).

### Upgrading an existing workspace

Migration `0003` preserves older chunks. They remain readable with `searchable=false` until reindexed. To backfill them or change providers, configure the target provider and key in `.env`, wait for active jobs to finish and run this command for each workspace with the updated image and schema.

```bash
docker compose run --rm --no-deps api python -m scripts.reindex_workspace <workspace_id>
docker compose up -d --wait api
```

The operator command reads published files from storage, reuses their chunk settings and may incur API charges. It stages new versions, then updates every pointer, the model and the index version in one transaction. Failure leaves the previous versions in place. A running API configured for a different model returns `409 embedding_model_mismatch` on search. Restart it with the matching configuration. For a single document on the same model, use `POST /documents/{document_id}/reindex` instead.

## Development

[uv](https://docs.astral.sh/uv/) is required. It installs Python 3.12 automatically.

```bash
uv sync
docker compose up -d --wait postgres redis s3
uv run alembic upgrade head
uv run python -m scripts.init_storage
uv run uvicorn app.main:create_app --factory --reload
```

Run the checks with these commands:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                        # Requires PostgreSQL, Redis and S3
uv run pytest -m "not integration"   # Runs without external services
uv run pre-commit install            # Run checks before each commit
```

Integration tests create a separate temporary database and apply migrations once per run. They need the `CREATEDB` privilege and permission to install `vector`, both available in the local Compose setup. Regular tests roll back their transaction after each scenario. Tests of concurrent requests need independent transactions, so they run on disposable copies of the test database.
