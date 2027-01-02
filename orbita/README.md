# Run Orbita with MiniMax or local answers

[RAG v1 and v2](../docs/orbita-rag-v2.md) · [Original expansion](../docs/orbita-rag.md) · [988 source files and paired labels](../datasets/orbita/) · [Advanced cases and results](../docs/orbita-advanced.md) · [React client](../frontend/README.md)

## Open the existing installation

The [live client](http://127.0.0.1:5173/) uses **MiniMax-M3.1-Flash** for answers. Its FastAPI process on port 18084 sends questions, selected excerpts and any enabled conversation history to MiniMax. This can incur API charges. Document ingestion, embeddings and retrieval stay local. The [local client](http://127.0.0.1:5188/) uses Qwen3 on port 18083. Both share the same index. The guest has viewer permissions. Open **Лаборатория → 200 вопросов** to compare the saved responses. Start with `ORB-Q155` to see how v2 combined two different budgets. Choose **Расширение базы** and filter by `ORB-Q181` for an archived rate that only becomes available after expansion. Click a source to inspect its published text. The chat uses the live API and starts with history disabled. The demo reader is shared by local browser sessions, so use synthetic questions only.

To restart the live app from the repository root, set `MINIMAX_API_KEY` in the private root `.env` file or the shell. The launcher passes it to the dedicated Flash process, verifies the synthetic corpus and enables the MiniMax recipient for that workspace. It does not expose the key to Vite. The database, object store, weights and generated accounts persist between starts.

```sh
docker compose --env-file .env.example -p knowledgehub-orbita -f docker-compose.yml -f docker-compose.demo.yml -f orbita/compose.yml up -d --wait api
uv run python orbita/flash.py on
cd frontend
npm run orbita
```

For local-only operation, skip `flash.py on` and use `npm run orbita:local` from `frontend`. To withdraw permission and stop a previously enabled Flash process, run `uv run python orbita/flash.py off` from the repository root. Switch to the local UI when Flash is disabled.

The [local API](http://127.0.0.1:18083/docs) and [Flash API](http://127.0.0.1:18084/docs) have separate loopback ports. The browser calls `/api/v1` through Vite. In both Orbita development modes, a same-origin loopback route exchanges the generated viewer login for a token pair. The browser never receives the account password. Both model servers use a private Docker network without published ports. The local API, ingestion workers and local benchmark do not have an external model key. The Flash process has no fallback answer model. The two APIs use separate answer cache keys. Only the local API has elevated request limits for bulk evaluation. Keep this configuration local.

The owner login is in `orbita/.local/owner.json`. To administer the demo, sign out of the reader profile and use the standard login form. Reloading the page in either Orbita mode starts a new viewer session. Keep all of `orbita/.local/` private. The regular `npm run dev` and the production build retain the standalone demo and standard sign-in.

## Review results offline

Using Python 3.12 with the project's locked dependencies, run `uv run python orbita/score.py`. It checks all source digests and compares v1 with v2 on the same 188 files without contacting a server. Add `--expansion` to compare the original v1 snapshots at 150 and 188 files. The [baseline](../datasets/orbita/results/base.json), [expanded inventory](../datasets/orbita/results/expand.json) and [full reindex](../datasets/orbita/results/reindex.json) record counts by format. Each run ([v1](../datasets/orbita/results/188.jsonl), [v2](../datasets/orbita/results/188-v2.jsonl)) stores each question ID, per-evidence ranks, answer, cited files and chunk indices, citation matches, usage and latency. Ranks start at 1. Null means the target quote was outside the first 20 results. The UI displays chunk numbers starting at 1 while the files store zero-based indices.

## Add the advanced collection

Run `uv run python orbita/seed.py advanced` on an existing 188-file Orbita workspace. It checks each original file, uploads only missing documents from the [800-file Markdown collection](../datasets/orbita/advanced/) and waits for publication. Rerunning the command resumes from the verified inventory. The resulting 988 documents fit the default 1,000-document quota with 12 slots left. Each of the 100 case families has eight documents. Search the document library for `SET-01` to see one complete family.

## Repeat the v2 evaluation on the current index

Run these commands from the repository root with the local models and API running. The benchmark and both control scripts connect to port 18083 even while the live client uses Flash.

```sh
uv run python orbita/seed.py check
uv run python orbita/cases.py
uv run python orbita/bench.py 988 --restart
uv run python orbita/score.py --advanced
```

The benchmark writes `988-v2.jsonl`. The optional scripts `controls.py` and `partial.py` write `controls-v2-988.jsonl` and `partial-v2-988.jsonl` on the expanded workspace. The former uses a 100-file allowlist and the latter tests 60 requests with a single allowed file each. The original v1 traces stay unchanged. The benchmark checks the inventory and the published evidence, then rejects degraded answers or zero input token usage. A restart resets the checkpoint only. After a recent run, allow the ten-minute answer cache to expire before repeating the same requests. Reset the checkpoint when changing code or model settings.

## Set up all three corpus stages on a fresh installation

Use Docker Compose with support for `!override` and `gpus: all`, an NVIDIA GPU available to Docker, uv, Node.js and npm. The measured setup used an RTX 5070 Ti and Node.js 24. First-time setup requires internet access to obtain dependencies, images and roughly 3.1 GB of public GGUF weights. No external inference service or paid API account is needed. The model downloader verifies both files by SHA-256. It reuses existing local files.

Run from the repository root. These commands create an isolated `knowledgehub-orbita` Compose project and record fresh v2 results for each stage. The optional 150-file run produces `150-v2.jsonl`. The UI uses the two archived v1 runs for the original expansion comparison. Leave the existing installation intact if you only need to inspect it. Once expanded, the workspace cannot run the 150-file stage again without a fresh snapshot. The scripts reject unexpected documents and preserve existing files.

```sh
uv sync --locked
uv run python orbita/models.py
docker compose --env-file .env.example -p knowledgehub-orbita -f docker-compose.yml -f docker-compose.demo.yml -f orbita/compose.yml up -d --build --wait api
uv run python orbita/seed.py base
uv run python orbita/bench.py 150
uv run python orbita/seed.py expand
uv run python orbita/seed.py reindex
uv run python orbita/bench.py 188
uv run python orbita/controls.py
uv run python orbita/partial.py
uv run python orbita/seed.py advanced
uv run python orbita/cases.py
uv run python orbita/bench.py 988
uv run python orbita/seed.py check
uv run python orbita/score.py --advanced
uv run python orbita/connect.py
cd frontend
npm ci
npm run orbita:local
```

Run each step only after the previous one succeeds. The benchmark commands resume their local checkpoints when the workspace, index version and question set match. Pass `--restart` to repeat a completed or interrupted benchmark for the current snapshot. The seed client polls published versions through FastAPI. Repeating `reindex` intentionally advances all document versions. The reader setup uses the project's local operator CLI to issue a one-time registration token and the standard membership API to grant viewer access. It sends no email.

To start the live client after setup, follow the MiniMax startup instructions above. The default UI integration test uses the real local stack with Qwen3. Run in `frontend` with `KH_ORBITA=1`. The following PowerShell example uses installed Chrome.

```powershell
$env:KH_ORBITA = '1'
$env:PLAYWRIGHT_CHANNEL = 'chrome'
npm.cmd run test:e2e
```

### Optional three-question Flash check

With the Flash service running, the [dedicated browser test](../frontend/tests/flash.spec.ts) submits three synthetic questions. It checks values and cited filenames. It can incur API charges. Use a fresh PowerShell session in `frontend` and clear the opt-in variable afterwards.

```powershell
$env:PLAYWRIGHT_CHANNEL = 'chrome'
$env:KH_FLASH = '1'
try { npm.cmd run test:e2e -- --retries=0 } finally { Remove-Item Env:KH_FLASH }
```

## Stop while retaining the index

Stop Vite in its terminal. From the repository root run

```sh
docker compose --env-file .env.example -p knowledgehub-orbita -f docker-compose.yml -f docker-compose.demo.yml -f orbita/compose.yml --profile flash stop
```

## Maintaining the dataset

Keep policies independent of a particular country. Use euros for monetary limits, UTC for clock times and neutral travel zones. Label archived rules with effective dates. Keep examples consistent with the decision at the start of the source. Never upload labels or run traces to the retrieval corpus. Add references using stable filenames and exact source quotations. Update the manifest and rerun the affected stages on a clean installation when changing source bytes.
