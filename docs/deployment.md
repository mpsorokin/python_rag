# Single-host production deployment

Use Docker Engine 25 or newer with Linux containers and Docker Compose 2.20.2 or newer. Run the commands from a checkout of the release, in a shell without exported development settings. The examples use Bash and Python 3.12. The stack uses named volumes and only publishes the API on loopback. Allow space for the document store, PostgreSQL, Redis AOF and a full cold backup.

## First start

Create a private, untracked `.env.prod` once. The command below refuses to overwrite an existing file. Preserve these credentials separately from the data backup. Use the same values for every subsequent startup and restore.

```bash
umask 077
python - <<'PY'
from secrets import token_hex
with open(".env.prod", "x", encoding="utf-8") as env:
    for key in ["JWT_SECRET", "POSTGRES_PASSWORD", "REDIS_PASSWORD", "S3_ACCESS_KEY", "S3_SECRET_KEY"]:
        print(f"PROD_{key}={token_hex(24)}", file=env)
    print("POSTGRES_USER=knowledgehub\nPOSTGRES_DB=knowledgehub\nS3_BUCKET=knowledgehub", file=env)
    print("MINIMAX_API_KEY=\nOPENAI_API_KEY=", file=env)
PY
```

Set the two API keys in the file. For Voyage, set `EMBEDDING_PROVIDER=voyage` and `VOYAGE_API_KEY` in place of the OpenAI key. Other optional application settings use the names from `.env.example`. The production file fixes the environment and internal addresses. The five `PROD_` variables prevent accidentally initializing volumes with the development passwords.

```bash
prod() { docker compose --env-file .env.prod -p knowledgehub-prod -f docker-compose.prod.yml "$@"; }
prod config --quiet
prod build api
prod up -d --no-build --wait api
curl -fsS http://127.0.0.1:8000/health/ready
prod ps -a
```

Expect HTTP 200 and `ok` for PostgreSQL, Redis and S3. Readiness does not call a model. The one-shot `init` runs Alembic, provisions the [request role](security.md#web-imports-and-workspace-policies) and creates the bucket before the API, two workers and single Beat scheduler start. Its expected exit status is zero. Inspect failures with `prod logs init api worker ocr`. Set `IMAGE_TAG` and `GIT_COMMIT` to identify a release. Record the image versions and CPU architecture alongside each physical backup.

The OCR worker consumes the `ocr` queue with concurrency one and a 2 GiB memory limit. Keep both workers running for upload, reindex and job recovery. The [optional monitoring stack](search-lab.md#monitoring) adds Prometheus, Jaeger and a provisioned Grafana dashboard.

Use a TLS reverse proxy, disable response buffering for SSE, set the proxy timeout above the generation deadline and restrict `FORWARDED_ALLOW_IPS` to the proxy addresses. Keep `/metrics` private and configure a separate `METRICS_TOKEN` if needed.

## Stop and upgrade

Drain traffic at the proxy, then run `prod stop`. Uvicorn allows 270 seconds for active requests inside a five-minute Compose grace period. Adjust both bounds if provider timeouts or the fallback chain increase. The worker has 16 minutes for warm shutdown, above the 900-second task limit. Celery uses late acknowledgements and prefetch one. Beat recovers expired job leases after restart. Compose keeps the data services up until the application processes stop.

For an upgrade, take a backup, build the selected release and run `prod up -d --no-build --wait api` again. Check readiness before routing traffic. If a migration prevents rollback, restore the pre-upgrade snapshot with its matching release.

## Cold backup

Schedule a maintenance window. This procedure stops writes to all three stores while copying their volumes together. It requires the PostgreSQL 18 volume layout in the production Compose file. Start with a new archive name each time.

```bash
umask 077
mkdir -p backups
prod stop
python -m scripts.snapshot backup backups/release.tar.gz
prod up -d --no-build --wait api
```

The script refuses a running project and writes a SHA-256 sidecar after tar succeeds. An archive without its sidecar is incomplete. Keep both files in encrypted storage off the host. The archive includes private documents, accounts, chat history and queued tasks. The checksum detects corruption. Restore only trusted archives.

## Restore to a new project

Use the same architecture, application release, storage versions, secrets and bucket name. Leave the source stopped to avoid port conflicts or processing the same queued work twice. Use an unused Compose project name. Restore refuses non-empty volumes. If extraction is interrupted, retry with a fresh project.

```bash
python -m scripts.snapshot restore backups/release.tar.gz --project knowledgehub-recovered
docker compose --env-file .env.prod -p knowledgehub-recovered -f docker-compose.prod.yml up -d --no-build --wait api
curl -fsS http://127.0.0.1:8000/health/ready
```

On a replacement host, build or load the matching application image first. Verify login, a known chat and its citations, document status and a search. Reindex a reference document to verify access to the original object. Real indexing and queued evaluations can incur charges. Keep using the recovered project name for subsequent operations, including `--project` on snapshots.

## Offline rehearsal

CI does not run this check. Run it locally before pushing changes to the image, the production Compose file, shutdown handling or snapshots. It needs uv and a free port 18081.

```bash
docker build -t knowledgehub-ai:stage11-check .
uv run python -m tests.deployment.rehearse
```

The rehearsal supplies disposable credentials and a local HTTP provider. It waits for a second document to reach embedding, reads the first SSE token and stops the entire stack. It checks the completed stream, snapshots the stopped volumes, starts a second project from that snapshot, checks history and publication, then reindexes from S3 and verifies a new chunk ID. It removes only the two randomly named rehearsal projects and their volumes.
