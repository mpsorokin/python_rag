# Single-host production deployment

Use Docker Engine 25 or newer with Linux containers and Docker Compose 2.20.2 or newer. Run the commands from a checkout of the release, in a shell without exported development settings. The examples use Bash and Python 3.12. The stack uses named volumes and only publishes the API on loopback. Allow space for the document store, PostgreSQL, Redis AOF and a full cold backup.

## First start

Create a private `.env.prod` once in the directory that will hold the releases, for example `/opt/knowledgehub`. The command below refuses to overwrite an existing file. Preserve these credentials separately from the data backup. Use the same values for every subsequent startup and restore.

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

Check out the commit into `/opt/knowledgehub/<commit>` and copy the [checked release](#prepare-a-release) into `releases/<commit>` inside it. Keep one such directory per release. Set `DOMAIN` in `.env.prod` to the public host name.

```bash
cd "/opt/knowledgehub/$COMMIT"
prod() {
  IMAGE_TAG=$COMMIT GIT_COMMIT=$COMMIT docker compose --env-file ../.env.prod -p knowledgehub-prod \
    -f docker-compose.prod.yml -f docker-compose.proxy.yml "$@"
}
python -m scripts.release_image load "releases/$COMMIT"
prod config --quiet
prod up -d --no-build --wait api
python -m scripts.release_image verify "releases/$COMMIT"
curl -fsS http://127.0.0.1:8000/health/ready
```

`load` compares the archive checksum and the image digest with the manifest. `verify` checks that init, API, both workers and Beat run that image, that the data services use the pinned digests and that the schema has the expected revision. Nothing is built on the server.

Expect HTTP 200 and `ok` for PostgreSQL, Redis and S3. Readiness does not call a model. The one-shot `init` runs Alembic, provisions the [request role](security.md#web-imports-and-workspace-policies) and creates the bucket before the API, two workers and single Beat scheduler start. Its expected exit status is zero. Inspect failures with `prod logs init api worker ocr`. Keep the manifest with each physical backup. It records the image versions and the CPU architecture.

The OCR worker consumes the `ocr` queue with concurrency one and a 2 GiB memory limit. Keep both workers running for upload, reindex and job recovery. The [optional monitoring stack](search-lab.md#monitoring) adds Prometheus, Jaeger and a provisioned Grafana dashboard.

## TLS proxy

[docker-compose.proxy.yml](../docker-compose.proxy.yml) runs Caddy with this [configuration](../deploy/Caddyfile). It obtains a certificate for `DOMAIN`, so ports 80 and 443 must be reachable. The API stays on loopback for checks. Start the proxy last with `prod up -d --no-build --no-deps proxy`.

- **Client addresses.** Caddy discards `X-Forwarded-For` from clients and sends its own. The API trusts only the fixed proxy address. Change `EDGE_PREFIX` if `10.83.0.0/28` is taken.
- **Metrics.** The proxy answers 404 for `/metrics`. Scrape the API inside the Compose network.
- **Streaming.** Caddy flushes `text/event-stream` at once. Do not add `flush_interval -1`, which also keeps paid generation running after a client disconnects. With Nginx, set `proxy_buffering off` and a read timeout above the generation deadline.
- **Body size.** The proxy allows 26 MiB. This is above the 25 MiB file limit plus multipart framing, so the API returns its own error for a file that is slightly too large.

## Prepare a release

Run this on a development machine with Docker and uv. GitHub does not run it, and it makes no paid calls.

```bash
uv run python -m tests.deployment.release HEAD --previous "$RUNNING_COMMIT"
```

The command takes the committed files only. It runs Ruff, mypy, pytest, the Alembic round trip and the keyword replay on disposable PostgreSQL, Redis and S3, with an 80% coverage threshold for `app/modules` and for `app/rag`. Then it builds the image once, saves it and rehearses the saved archive:

- the [recovery rehearsal](../tests/deployment/rehearse.py): shutdown during streaming, cold backup, restore and OCR
- the [upgrade rehearsal](../tests/deployment/upgrade.py): an upgrade from the previous release with a queued job, a failed migration, the proxy and both kinds of rollback

Any failure stops the release. On success `releases/<commit>` holds `image.tar.gz` and `manifest.json` with the commit, image digest, Alembic revision, service versions, coverage and rehearsal results. Copy both files to the server. For the very first release, pass any earlier commit that has the production Compose file as the previous one. The [paid evaluation](../README.md#development) remains a separate decision.

## Upgrade

Create a dedicated account for release checks once, with `POST /api/v1/auth/register`, and export its `SMOKE_EMAIL` and `SMOKE_PASSWORD`. Run the check on the current release before its first upgrade. This creates the reference workspace in a format that the current release can read after a rollback.

```bash
smoke() { prod exec -T -e SMOKE_EMAIL -e SMOKE_PASSWORD api python - < "/opt/knowledgehub/$1/scripts/smoke.py"; }
```

Keep the output of the commands below as the record of the upgrade. Start in the directory of the running release, with `COMMIT` set to it.

1. Close the traffic with `date -u; prod stop proxy`. The proxy refuses new connections and waits up to five minutes for active answers.
2. Stop the rest with `prod stop`. Uvicorn allows 270 seconds for active requests and the workers 16 minutes for running tasks, above the 900-second task limit. Queued jobs stay in Redis and PostgreSQL. Adjust the bounds if provider timeouts increase.
3. Take a [cold backup](#cold-backup) with a new name.
4. Change to the directory of the new release and set `COMMIT` to it. Run `load`, `prod up -d --no-build --wait api` and `verify` as for the first start. Migrations wait at most five seconds for a lock. After a failure the whole migration rolls back and the API does not start.
5. Run `smoke "$COMMIT"`. It logs in, finds the reference document and expects a first token and a `completed` event with a citation. It makes real model calls.
6. Open the traffic with `prod up -d --no-build --no-deps proxy; date -u`. Run the check once more through the public address: `SMOKE_URL=https://$DOMAIN uv run python -m scripts.smoke` from any machine with the project.

## Roll back

**Opening the traffic is the point of no return for the snapshot.** Until then nobody has written anything new, and both ways back are safe. Afterwards a restore destroys every later document, message and account.

| State | Schema works with the previous image | Schema does not |
|---|---|---|
| Migration failed | Start the previous release normally. The schema has not changed | Same |
| Migrated, traffic still closed | Previous image | Restore the snapshot |
| Traffic opened | Previous image, only if `after_traffic` is true | Stop writes and fix forward. Do not restore |

`upgrade.image_rollback` in the manifest answers the questions for this pair of releases: `before_traffic` covers the schema and existing data, `after_traffic` also covers data written by the new release with default settings. New features need a separate look, see [migrations](#migrations).

**Previous image.** Stop the application, then start the previous release without `init`, because its Alembic does not know the new revision. For the same reason, do not run a plain `prod up` until the next upgrade.

```bash
prod stop proxy && prod stop api worker ocr beat
cd "/opt/knowledgehub/$PREVIOUS" && COMMIT=$PREVIOUS
prod up -d --no-build --no-deps --wait api worker ocr beat
python -m scripts.release_image verify --rollback "releases/$COMMIT"
```

**Snapshot.** Run `prod stop`, change to the directory of the previous release and [restore to a new project](#restore-to-a-new-project). Use its name from then on. Keep the old volumes until the restored project has been checked.

In both cases run `smoke` with the commit that contains the script before you open the traffic.

**After the traffic has been opened** and the previous image cannot read the new data, close the traffic and keep the volumes. Take another backup, compare the affected rows with the old snapshot and prepare a fix or a data transfer. Never automate a restore at this stage.

## Migrations

- A release must work with the schema of the next one. Add columns as nullable or with a default. Stop using a column in one release and drop it in a later one, when the release that used it is no longer a rollback target. The rehearsal reports removed columns and then treats the image rollback as unavailable.
- Backfill large tables in batches outside the migration. Create large indexes with `CONCURRENTLY` in a migration of their own.
- New enum values and new settings can also be unreadable for the previous image, even when the schema fits.

| Migration | Previous image on the new schema | After the traffic has been opened |
|---|---|---|
| 0009 row policies | Works. It connects as the table owner, whom the policies do not restrict | Works |
| 0010 formats | Works | Fails for CSV, image and OCR documents uploaded since. Delete them or fix forward. The old release has no OCR worker either |
| 0011 reviews | Works. The columns are nullable | Works. Reviews stay hidden |

Releases up to `b714d13` reject workspace settings they do not know. A workspace created or changed by a newer release is unreadable for them. Later releases ignore unknown settings.

## Cold backup

Schedule a maintenance window. This procedure stops writes to all three stores while copying their volumes together. It requires the PostgreSQL 18 volume layout in the production Compose file. Start with a new archive name each time.

```bash
umask 077
mkdir -p ../backups
prod stop proxy && prod stop
python -m scripts.snapshot backup ../backups/release.tar.gz --env-file ../.env.prod
prod up -d --no-build --wait api
prod up -d --no-build --no-deps proxy
```

The script refuses a running project and writes a SHA-256 sidecar after tar succeeds. An archive without its sidecar is incomplete. Keep both files in encrypted storage off the host. The archive includes private documents, accounts, chat history and queued tasks. The checksum detects corruption. Restore only trusted archives.

## Restore to a new project

Use the same architecture, application release, storage versions, secrets and bucket name. Leave the source stopped to avoid port conflicts or processing the same queued work twice. Use an unused Compose project name. Restore refuses non-empty volumes. If extraction is interrupted, retry with a fresh project.

```bash
python -m scripts.snapshot restore ../backups/release.tar.gz --env-file ../.env.prod --project knowledgehub-recovered
IMAGE_TAG=$COMMIT docker compose --env-file ../.env.prod -p knowledgehub-recovered -f docker-compose.prod.yml up -d --no-build --wait api
curl -fsS http://127.0.0.1:8000/health/ready
```

On a replacement host, load the matching application image first. Verify login, a known chat and its citations, document status and a search. Reindex a reference document to verify access to the original object. Real indexing and queued evaluations can incur charges. Keep using the recovered project name for subsequent operations, including `--project` on snapshots.

## Offline rehearsal

[Preparing a release](#prepare-a-release) includes this check. Run it alone before pushing changes to the image, the production Compose file, shutdown handling or snapshots. CI does not run it.

```bash
docker build -t knowledgehub-ai:check .
uv run python -m tests.deployment.rehearse check
```

The rehearsal supplies disposable credentials and a local HTTP provider. It waits for a second document to reach embedding, reads the first SSE token and stops the entire stack. It checks the completed stream, snapshots the stopped volumes, starts a second project from that snapshot, checks history and publication, then reindexes from S3 and verifies a new chunk ID. It removes only the two randomly named rehearsal projects and their volumes.
