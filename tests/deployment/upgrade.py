"""Upgrade a populated previous release, then roll it back with the image and with a snapshot.

Runs on disposable Compose projects with the offline provider. Writes a report without secrets.
"""

import argparse
import json
import os
import secrets
import ssl
import subprocess
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPSConnection
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from app.modules.documents.uploads import MAX_FILE_BYTES
from scripts import smoke
from scripts.release_image import read_manifest, revision, verify
from scripts.snapshot import snapshot
from tests.deployment.rehearse import compose_command, free_port, invite, prepare_environment

FORGED_IP = "203.0.113.9"
COLUMNS = (
    "SELECT table_name || '.' || column_name FROM information_schema.columns "
    "WHERE table_schema = 'public' ORDER BY 1"
)


@dataclass
class Release:
    command: list[str]
    project: str
    tag: str
    tree: Path

    def run(self, *args: str, stdin: str | None = None, ok: bool = True) -> str:
        result = subprocess.run(  # noqa: S603
            [*self.command, *args],
            check=ok,
            env={**os.environ, "IMAGE_TAG": self.tag},
            input=stdin,
            stdout=subprocess.PIPE,
            text=True,
        )
        if not ok and result.returncode == 0:
            raise AssertionError(f"Expected a failure of {args}")
        return result.stdout.strip()

    def up(self, *args: str) -> None:
        self.run("up", "-d", "--no-build", "--wait", *args)

    def sql(self, query: str) -> str:
        script = 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At'
        return self.run("exec", "-T", "postgres", "sh", "-c", script, stdin=query)

    def app(self) -> list[str]:
        """Long-running services of the application image."""
        services = json.loads(self.run("config", "--format", "json"))["services"]
        return [
            name
            for name, service in services.items()
            if service["image"].startswith("knowledgehub-ai:") and name != "init"
        ]


def local_url() -> str:
    return f"http://127.0.0.1:{os.environ['API_PORT']}"


def edge_url() -> str:
    return f"https://localhost:{os.environ['HTTPS_PORT']}"


def client(url: str = "", verify: ssl.SSLContext | bool = True) -> httpx.Client:
    return httpx.Client(
        base_url=(url or local_url()) + "/api/v1", timeout=60, trust_env=False, verify=verify
    )


def sign_up(release: Release, email: str) -> tuple[dict[str, str], httpx.Client]:
    account = {"email": email, "password": secrets.token_hex(16)}
    api = client()
    # Releases before 0012 have open registration only.
    closed = (release.tree / "scripts/accounts.py").exists()
    invitation = {"invitation": invite(release.command, email)} if closed else {}
    api.post("/auth/register", json=account | invitation).raise_for_status()
    return account, api


def sign_in(api: httpx.Client, account: dict[str, str]) -> None:
    token = api.post("/auth/login", json=account).raise_for_status().json()["access_token"]
    api.headers["Authorization"] = f"Bearer {token}"


@dataclass
class Data:
    """What a user of the previous release must find after every step."""

    account: dict[str, str]
    path: str
    messages: str
    history: list[dict[str, Any]]

    def check(self, api: httpx.Client) -> None:
        sign_in(api, self.account)
        found = api.get(self.messages).raise_for_status().json()["items"]
        for before, after in zip(self.history, found, strict=True):
            # A newer release may add fields.
            assert after | before == after, (before, after)
        assert found[-1]["sources"], found
        smoke.check(api, **self.account)


def upload(api: httpx.Client, path: str, name: str) -> str:
    files = {"file": (name, f"{name} describes release {uuid4().hex}.")}
    return str(api.post(f"{path}/documents", files=files).raise_for_status().json()["id"])


def status(api: httpx.Client, document: str) -> str:
    return str(api.get(f"/documents/{document}/status").raise_for_status().json()["status"])


def searchable(api: httpx.Client, path: str, name: str) -> bool:
    body = {"query": "release", "filters": {"filename": name}}
    return bool(api.post(f"{path}/search", json=body).raise_for_status().json()["items"])


def seed(api: httpx.Client, account: dict[str, str]) -> Data:
    smoke.check(api, **account)
    workspace = smoke.find(api, "/workspaces", "name", smoke.NAME)
    assert workspace
    path = f"/workspaces/{workspace['id']}"
    chat = api.post(f"{path}/conversations").raise_for_status().json()["id"]
    messages = f"/conversations/{chat}/messages"
    api.post(messages, json={"question": smoke.QUESTION}).raise_for_status()
    history = api.get(messages).raise_for_status().json()["items"]
    assert history[-1]["status"] == "answered" and history[-1]["sources"]
    return Data(account, path, messages, history)


def fail_migration(new: Release) -> None:
    """Block the version table: the migration must time out and leave the old schema."""
    new.up("postgres", "s3")
    before = new.sql(COLUMNS), revision(new.project)
    lock = "BEGIN; LOCK TABLE alembic_version IN EXCLUSIVE MODE; SELECT pg_sleep(600);"
    psql = 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$0"'
    command = [*new.command, "exec", "-T", "postgres", "sh", "-c", psql, lock]
    held = "SELECT count(*) FROM pg_locks WHERE mode = 'ExclusiveLock' AND relation = "
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as holder:  # noqa: S603
        try:
            for _ in range(50):
                if new.sql(held + "'alembic_version'::regclass AND granted") == "1":
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("The lock was not taken")
            new.run("up", "-d", "--no-build", "--wait", "api", ok=False)
        finally:
            new.sql(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE query LIKE '%pg_sleep(600)%' AND pid <> pg_backend_pid()"
            )
            holder.wait(timeout=30)
    assert "lock timeout" in new.run("logs", "init")
    assert (new.sql(COLUMNS), revision(new.project)) == before


def trust_proxy(new: Release) -> ssl.SSLContext:
    """DOMAIN=localhost makes Caddy issue the certificate from its own authority."""
    for _ in range(50):
        path = "/data/caddy/pki/authorities/local/root.crt"
        root = new.run("exec", "-T", "proxy", "sh", "-c", f"cat {path} 2>/dev/null || true")
        if root:
            return ssl.create_default_context(cadata=root)
        time.sleep(0.2)
    raise AssertionError("No certificate authority")


def counted_ips(new: Release, url: str, tls: ssl.SSLContext) -> set[str]:
    """Send a forged address and return the addresses charged by the rate limiter."""
    scan = 'redis-cli -n "${REDIS_CACHE_DB:-1}" --scan --pattern "rate:auth_ip:*"'
    clear = f"{scan} | xargs -r redis-cli -n 1 del"
    new.run("exec", "-T", "redis", "sh", "-c", clear)
    wrong = {"email": "nobody@example.com", "password": "wrong-password"}
    with client(url, tls) as api:
        for _ in range(5):
            response = api.post("/auth/login", json=wrong, headers={"X-Forwarded-For": FORGED_IP})
            assert response.status_code == 401, response.text
    keys = new.run("exec", "-T", "redis", "sh", "-c", scan).splitlines()
    return {key.removeprefix("rate:auth_ip:") for key in keys}


def check_proxy(new: Release, data: Data) -> dict[str, int]:
    new.up("proxy")
    tls = trust_proxy(new)
    with client(edge_url(), tls) as api:
        timings = smoke.check(api, **data.account)
        # The offline provider waits five seconds between two tokens.
        assert timings["completed_ms"] - timings["first_token_ms"] > 3000, timings

        token = {"Authorization": f"Bearer {os.environ['METRICS_TOKEN']}"}
        with httpx.Client(trust_env=False, headers=token) as direct:
            assert direct.get(f"{local_url()}/metrics").status_code == 200
        for path in ("/metrics", "/metrics/", "//metrics", "/%6detrics", "/x/../metrics"):
            target = httpx.URL(edge_url()).copy_with(raw_path=path.encode())
            assert api.get(target, headers=token).status_code == 404, path

        proxied, direct_ips = counted_ips(new, edge_url(), tls), counted_ips(new, local_url(), tls)
        assert len(proxied) == 1 and not proxied & {FORGED_IP, os.environ["EDGE_PREFIX"] + ".2"}, (
            proxied
        )
        assert len(direct_ips) == 1 and FORGED_IP not in direct_ips, direct_ips

        # A file of the exact limit reaches the type check. One byte more does not.
        for size, expected in ((MAX_FILE_BYTES, 415), (MAX_FILE_BYTES + 1, 413)):
            files = {"file": ("large.pdf", bytes(size))}
            response = api.post(f"{data.path}/documents", files=files)
            assert response.status_code == expected, response.text
            assert response.json()["error"]["code"]
        # A larger one is refused by its declared length, before the body is sent.
        port = int(os.environ["HTTPS_PORT"])
        with closing(HTTPSConnection("localhost", port, timeout=10, context=tls)) as raw:
            raw.putrequest("POST", f"/api/v1{data.path}/documents")
            raw.putheader("Authorization", api.headers["Authorization"])
            raw.putheader("Content-Type", "multipart/form-data; boundary=x")
            raw.putheader("Content-Length", str(2 * MAX_FILE_BYTES))
            raw.endheaders(b"--x\r\n")
            assert raw.getresponse().status == 413

        # Closing the browser must stop the paid generation.
        chat = api.post(f"{data.path}/conversations").raise_for_status().json()["id"]
        messages = f"/conversations/{chat}/messages"
        question = {"question": smoke.question()}
        with api.stream("POST", f"{messages}/stream", json=question) as response:
            assert "event: token" in response.raise_for_status().iter_lines()
        time.sleep(1)
        items = api.get(messages).raise_for_status().json()["items"]
        assert items[-1]["status"] == "cancelled", items[-1]
        api.delete(f"/conversations/{chat}").raise_for_status()
    print("Verified TLS, streaming, private metrics, client addresses and body limits", flush=True)
    return timings


def close_traffic(new: Release, data: Data) -> None:
    """Stop the proxy in the middle of an answer. It must finish, and new requests must fail."""
    tls = trust_proxy(new)
    with client(edge_url(), tls) as api:
        sign_in(api, data.account)
        chat = api.post(f"{data.path}/conversations").raise_for_status().json()["id"]
        path = f"/conversations/{chat}"
        question = {"question": smoke.question()}
        with api.stream("POST", f"{path}/messages/stream", json=question) as response:
            lines = response.raise_for_status().iter_lines()
            assert "event: token" in lines
            with subprocess.Popen([*new.command, "stop", "proxy"]) as stopping:  # noqa: S603
                time.sleep(1.5)
                with client(edge_url(), tls) as late:
                    try:
                        late.get("/workspaces")
                    except httpx.TransportError:
                        pass
                    else:
                        raise AssertionError("The proxy accepts new connections")
                assert "event: completed" in lines
                assert stopping.wait(timeout=60) == 0
    with client() as api:
        sign_in(api, data.account)
        api.delete(path).raise_for_status()
    print("Closed the traffic without interrupting an answer", flush=True)


def accepted(check: Any, *args: object) -> bool:
    """Turn a failed check of the previous release into a result for the report."""
    try:
        check(*args)
    except (AssertionError, SystemExit, httpx.HTTPError, subprocess.CalledProcessError) as exc:
        print(f"The previous release is incompatible: {type(exc).__name__}", flush=True)
        return False
    return True


def read_new_data(api: httpx.Client, account: dict[str, str], path: str, document: str) -> None:
    sign_in(api, account)
    api.get("/workspaces").raise_for_status()
    api.get(f"{path}/documents").raise_for_status()
    assert status(api, document) == "ready"
    assert searchable(api, path, "created-by-new.txt")


def exercise(
    old: Release, new: Release, restored: Release, archive: Path, manifest: dict[str, Any]
) -> dict[str, Any]:
    old.up("api")
    account, api = sign_up(old, "release@example.com")
    data = seed(api, account)
    old.run("stop", "worker")
    queued = upload(api, data.path, "queued.txt")
    assert status(api, queued) == "pending"
    columns, old_revision = set(old.sql(COLUMNS).split()), revision(old.project)
    migrates = old_revision != manifest["revision"]

    closed = time.monotonic()
    old.run("stop")
    snapshot(old.command, archive, restore=False)
    downtime = time.monotonic() - closed

    if migrates:
        fail_migration(new)
        # The queued job must survive until the upgrade, so start no workers.
        old.up("--no-deps", "redis", "api")
        data.check(api)
        old.run("stop")
        print("Returned to the previous image after a failed migration", flush=True)

    started = time.monotonic()
    new.up("api")
    verify(manifest, new.project)
    script = Path(smoke.__file__).read_text(encoding="utf-8")
    os.environ.update(SMOKE_EMAIL=account["email"], SMOKE_PASSWORD=account["password"])
    options = ("-T", "-e", "SMOKE_EMAIL", "-e", "SMOKE_PASSWORD")
    new.run("exec", *options, "api", "python", "-", stdin=script)
    downtime += time.monotonic() - started

    data.check(api)
    removed = columns - set(new.sql(COLUMNS).split())
    smoke.wait_ready(api, queued)
    assert searchable(api, data.path, "queued.txt")
    uploaded = upload(api, data.path, "uploaded.txt")
    smoke.wait_ready(api, uploaded)
    print("Upgraded, kept history and finished the queued job", flush=True)
    timings = check_proxy(new, data)

    # A separate account: unreadable new data must not hide the state of the old data.
    other, newcomer = sign_up(new, "new@example.com")
    sign_in(newcomer, other)
    space = newcomer.post("/workspaces", json={"name": "new"}).raise_for_status().json()["id"]
    created = upload(newcomer, f"/workspaces/{space}", "created-by-new.txt")
    smoke.wait_ready(newcomer, created)

    close_traffic(new, data)
    new.run("stop", *(name for name in new.app() if name != "api"))
    left = upload(api, data.path, "left.txt")
    new.run("stop", "api")
    rollback = time.monotonic()
    image_rollback = not removed and accepted(roll_back, old, api, data, left)
    rollback_seconds = time.monotonic() - rollback
    new_data = image_rollback and accepted(
        read_new_data, newcomer, other, f"/workspaces/{space}", created
    )

    # Simulate a schema that the previous release cannot use.
    old.run("stop", *old.app())
    new.sql("ALTER TABLE messages RENAME COLUMN content TO renamed")
    assert not accepted(roll_back, old, api, data, left), "An incompatible schema went unnoticed"
    old.run("stop")
    new.run("stop")
    restore = time.monotonic()
    snapshot(restored.command, archive, restore=True)
    restored.up("api")
    data.check(api)
    restore_seconds = time.monotonic() - restore
    assert revision(restored.project) == old_revision
    smoke.wait_ready(api, queued)
    assert searchable(api, data.path, "queued.txt")
    # The snapshot predates this upload. This is why restoring ends when traffic opens.
    assert api.get(f"/documents/{uploaded}/status").status_code == 404
    print("Restored the snapshot with the previous release", flush=True)
    return {
        "revision_before": old_revision,
        "revision_after": manifest["revision"],
        "failed_migration": "schema unchanged" if migrates else "no migrations",
        "removed_columns": sorted(removed),
        "downtime_seconds": round(downtime, 1),
        "proxy": timings,
        "image_rollback": {
            "before_traffic": image_rollback,
            "after_traffic": new_data,
            "seconds": round(rollback_seconds, 1),
        },
        "snapshot_rollback": {"before_traffic": True, "seconds": round(restore_seconds, 1)},
    }


def roll_back(old: Release, api: httpx.Client, data: Data, left: str) -> None:
    # Skip init: the previous image does not know the new Alembic revision.
    old.up("--no-deps", *old.app())
    data.check(api)
    smoke.wait_ready(api, left)
    assert searchable(api, data.path, "left.txt")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path, help="Folder with manifest.json")
    parser.add_argument("previous_tree", type=Path, help="Source tree of the previous release")
    parser.add_argument("previous_tag", help="Image tag of the previous release")
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    manifest = read_manifest(args.release)
    tag = manifest["image"]["tag"].split(":")[1]
    prepare_environment(tag)
    os.environ.update(
        DOMAIN="localhost",
        EDGE_PREFIX=os.environ.get("EDGE_PREFIX", "10.83.0"),
        HTTP_PORT=free_port(),
        HTTPS_PORT=free_port(),
        METRICS_TOKEN=secrets.token_hex(24),
    )
    project = f"kh-upgrade-{uuid4().hex[:12]}"
    restore = project + "-restore"
    previous = args.previous_tree
    new = Release(
        compose_command(Path(), project, "docker-compose.proxy.yml"), project, tag, Path()
    )
    old = Release(compose_command(previous, project), project, args.previous_tag, previous)
    restored = Release(compose_command(previous, restore), restore, args.previous_tag, previous)
    with tempfile.TemporaryDirectory() as folder:
        try:
            report = exercise(old, new, restored, Path(folder) / "snapshot.tar.gz", manifest)
        except BaseException:
            for release in (new, restored):
                print(release.run("logs", "--tail", "30"), flush=True)
            raise
        finally:
            for release in (new, restored):
                release.run("down", "-v", "--remove-orphans")
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
