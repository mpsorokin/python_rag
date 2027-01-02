"""Exercise the production image on two disposable Compose projects, without provider keys."""

import argparse
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pymupdf

from scripts.snapshot import snapshot

COMPOSE = "docker-compose.prod.yml"


def wait_job(api: httpx.Client, doc: str, expected: str) -> None:
    for _ in range(150):
        status = api.get(f"/documents/{doc}/status").raise_for_status().json()
        assert status["status"] != "failed", status
        if status["status"] == expected:
            return
        time.sleep(0.2)
    raise AssertionError(status)


def check_ocr(api: httpx.Client, path: str) -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=400, height=120)
        page.insert_text((32, 66), "ATLAS 4290", fontsize=32)
        png = page.get_pixmap().tobytes("png")
    with pymupdf.open() as scan:
        page = scan.new_page(width=400, height=120)
        page.insert_image(page.rect, stream=png)
        scanned_pdf = scan.tobytes()
    for name, data, option in (("scan.png", png, ""), ("scan.pdf", scanned_pdf, "?ocr=true")):
        response = api.post(f"{path}/documents{option}", files={"file": (name, data)})
        doc = response.raise_for_status().json()["id"]
        wait_job(api, doc, "ready")
        query = {
            "query": "ATLAS",
            "filters": {"filename": name},
            "options": {"search_mode": "keyword", "reranking_enabled": False},
        }
        hits = api.post(f"{path}/retrieve", json=query).raise_for_status().json()["items"]
        assert hits[0]["document_id"] == doc and "4290" in hits[0]["content"]
        if name == "scan.png":
            assert api.get(f"/documents/{doc}/image").raise_for_status().content == png
    print("Verified OCR queue, PNG and scanned PDF retrieval", flush=True)


def run(compose: list[str], *args: str) -> None:
    subprocess.run([*compose, *args], check=True)  # noqa: S603


def output(compose: list[str], *args: str, stdin: str | None = None) -> str:
    result = subprocess.run(  # noqa: S603
        [*compose, *args], check=True, input=stdin, stdout=subprocess.PIPE, text=True
    )
    return result.stdout.strip()


def invite(compose: list[str], email: str) -> str:
    """Production registration is closed. The operator prints the first token."""
    command = ("run", "--rm", "--no-deps", "-T", "init", "python", "-m", "scripts.accounts")
    return output(compose, *command, "invite", email)


def check_rights(compose: list[str]) -> None:
    """Each process runs with its own database role and without foreign secrets."""
    script = """
import asyncio, asyncpg, os
async def main():
    connection = await asyncpg.connect(
        host=os.environ["POSTGRES_HOST"], database=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"])
    for statement in ("CREATE TABLE extra (id int)", "ALTER TABLE documents ADD COLUMN extra int",
                      "SELECT password_hash FROM users" if "worker" in os.environ["POSTGRES_USER"]
                      else "SELECT content FROM document_chunks"):
        try:
            await connection.execute(statement)
        except asyncpg.InsufficientPrivilegeError:
            continue
        raise SystemExit("Allowed: " + statement)
    print(await connection.fetchval("SELECT session_user"))
asyncio.run(main())
"""
    for service, role in (
        ("api", "knowledgehub_api"),
        ("worker", "knowledgehub_worker"),
        ("ocr", "knowledgehub_worker"),
    ):
        assert output(compose, "exec", "-T", service, "python", "-", stdin=script) == role
    for service, absent in (
        ("beat", ("JWT_SECRET", "POSTGRES_PASSWORD", "S3_SECRET_KEY", "MINIMAX_API_KEY")),
        ("ocr", ("JWT_SECRET", "API_DB_PASSWORD", "MINIMAX_API_KEY")),
        ("worker", ("JWT_SECRET", "API_DB_PASSWORD")),
        ("api", ("API_DB_PASSWORD", "WORKER_DB_PASSWORD")),
    ):
        names = {
            line.split("=")[0] for line in output(compose, "exec", "-T", service, "env").split()
        }
        assert not names & set(absent), (service, names & set(absent))
    print("Verified database roles and the secrets of each process", flush=True)


def check_background(compose: list[str], api: httpx.Client, path: str) -> None:
    """Evaluation, recovery and cleanup use the rights of the worker role."""
    body = {"suite": "keyword", "budget_usd": "0.01"}
    run_id = api.post(f"{path}/evaluations", json=body).raise_for_status().json()["id"]
    celery = ("celery", "-A", "app.workers.celery_app:app", "call", "knowledgehub.cleanup")
    output(compose, "exec", "-T", "worker", *celery)
    expected = [f"Task knowledgehub.{name}[" for name in ("recover", "cleanup")]
    deadline = time.monotonic() + 120
    while True:
        report = api.get(f"/evaluations/{run_id}").raise_for_status().json()
        lines = [
            line
            for line in output(compose, "logs", "--no-log-prefix", "worker").splitlines()
            if "succeeded" in line
        ]
        done = all(any(item in line for line in lines) for item in expected)
        if report["status"] == "completed" and done:
            break
        assert report["status"] in ("queued", "running", "completed"), report["status"]
        assert time.monotonic() < deadline, (report["status"], lines)
        time.sleep(1)
    print("Verified evaluation, recovery and cleanup", flush=True)


SECRETS = (
    "JWT_SECRET",
    "POSTGRES_PASSWORD",
    "API_DB_PASSWORD",
    "WORKER_DB_PASSWORD",
    "REDIS_PASSWORD",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
)
# Runs in init, which reaches every data service. Exit codes of the clients would hide the reason.
_TRY_CREDENTIALS = """
import asyncio, asyncpg, botocore.exceptions, os, redis
from app.core.config import get_init_settings
from app.providers.storage.s3 import create_s3_client
from pydantic import SecretStr
secrets = {name: os.environ["TRY_" + name] for name in os.environ["TRY"].split()}
async def main():
    settings = get_init_settings()
    accepted = []
    for user, name in ((settings.postgres_user, "POSTGRES_PASSWORD"),
                       ("knowledgehub_api", "API_DB_PASSWORD"),
                       ("knowledgehub_worker", "WORKER_DB_PASSWORD")):
        try:
            connection = await asyncpg.connect(host=settings.postgres_host, user=user,
                database=settings.postgres_db, password=secrets[name])
            await connection.close()
            accepted.append(name)
        except asyncpg.InvalidPasswordError:
            pass
    try:
        redis.Redis("redis", password=secrets["REDIS_PASSWORD"]).ping()
        accepted.append("REDIS_PASSWORD")
    except redis.AuthenticationError:
        pass
    keys = {key: SecretStr(secrets[key.upper()]) for key in ("s3_access_key", "s3_secret_key")}
    async with create_s3_client(settings.model_copy(update=keys)) as s3:
        try:
            await s3.list_objects_v2(Bucket=settings.s3_bucket, MaxKeys=1)
            accepted.append("S3_SECRET_KEY")
        except botocore.exceptions.ClientError as exc:
            assert exc.response["Error"]["Code"] in (
                "InvalidAccessKeyId", "SignatureDoesNotMatch", "AccessDenied"), exc
    print(*accepted)
asyncio.run(main())
"""


def accepted_credentials(compose: list[str], values: dict[str, str]) -> set[str]:
    os.environ.update({f"TRY_{name}": value for name, value in values.items()})
    os.environ["TRY"] = " ".join(values)
    # Only names reach the command line.
    options = [item for name in ("TRY", *(f"TRY_{n}" for n in values)) for item in ("-e", name)]
    command = ("run", "--rm", "--no-deps", "-T", *options, "init", "python", "-")
    return set(output(compose, *command, stdin=_TRY_CREDENTIALS).split())


def rotate(compose: list[str], api: httpx.Client, credentials: dict[str, str]) -> None:
    """Replace every secret on volumes that already hold data, as after a leak."""
    old = {name: os.environ[f"PROD_{name}"] for name in SECRETS}
    stores = set(SECRETS) - {"JWT_SECRET", "S3_ACCESS_KEY"}
    assert accepted_credentials(compose, old) == stores
    login = api.post("/auth/login", json=credentials).raise_for_status().json()

    run(compose, "stop", "api", "worker", "ocr", "beat")
    new = {name: secrets.token_hex(24) for name in SECRETS}
    # The image only reads POSTGRES_PASSWORD when it creates a volume.
    psql = 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
    statement = f"ALTER ROLE CURRENT_USER PASSWORD '{new['POSTGRES_PASSWORD']}';"
    output(compose, "exec", "-T", "postgres", "sh", "-c", psql, stdin=statement)
    os.environ.update({f"PROD_{name}": value for name, value in new.items()})
    run(compose, "up", "-d", "--no-build", "--wait", "api")
    command = ("run", "--rm", "--no-deps", "-T", "init", "python", "-m", "scripts.accounts")
    output(compose, *command, "revoke-sessions", "--all")

    assert accepted_credentials(compose, old) == set()
    assert accepted_credentials(compose, new) == stores
    stale = {"Authorization": f"Bearer {login['access_token']}"}
    assert api.get("/auth/me", headers=stale).status_code == 401
    refresh = api.post("/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert refresh.status_code == 401
    token = api.post("/auth/login", json=credentials).raise_for_status().json()["access_token"]
    api.headers["Authorization"] = f"Bearer {token}"
    print("Rotated all secrets, the old ones are rejected", flush=True)


def exercise(source: list[str], target: list[str], archive: Path) -> None:
    run(source, "up", "-d", "--no-build", "--wait", "api")
    port = os.environ["API_PORT"]
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}/api/v1", timeout=30, trust_env=False
    ) as api:
        credentials = {"email": "worker@example.com", "password": secrets.token_hex(16)}
        assert api.post("/auth/register", json=credentials).status_code == 403
        invitation = {"invitation": invite(source, credentials["email"])}
        api.post("/auth/register", json=credentials | invitation).raise_for_status()
        token = api.post("/auth/login", json=credentials).raise_for_status().json()["access_token"]
        api.headers["Authorization"] = f"Bearer {token}"
        workspace = api.post("/workspaces", json={"name": "CI"}).raise_for_status().json()["id"]
        path = f"/workspaces/{workspace}"

        def upload(text: str) -> str:
            result = api.post(f"{path}/documents", files={"file": ("sample.txt", text)})
            return str(result.raise_for_status().json()["id"])

        first = upload("Tokens expire after 15 minutes.")
        wait_job(api, first, "ready")
        conversation = api.post(f"{path}/conversations").raise_for_status().json()
        messages = f"/conversations/{conversation['id']}/messages"
        second = upload("pending while the worker is stopping")
        wait_job(api, second, "embedding")
        question = {"question": "When do tokens expire?"}
        with api.stream("POST", f"{messages}/stream", json=question) as stream:
            lines = stream.raise_for_status().iter_lines()
            assert next(line for line in lines if line == "event: token")
            with subprocess.Popen([*source, "stop"]) as stopping:  # noqa: S603
                rest = list(lines)
                assert "event: completed" in rest and "15 minutes" in rest[-2], rest
                assert stopping.wait(timeout=120) == 0
        print("Stream completed during shutdown", flush=True)
        snapshot(source, archive, restore=False)
        snapshot(target, archive, restore=True)
        run(target, "up", "-d", "--no-build", "--wait", "api")
        history = api.get(messages).raise_for_status().json()["items"]
        assert history[-1]["status"] == "answered" and "15 minutes" in history[-1]["content"]
        assert history[-1]["sources"][0]["document_id"] == first
        status = api.get(f"/documents/{second}/status").raise_for_status().json()
        assert status["status"] == "ready" and status["searchable"], status
        api.post(f"/documents/{first}/reindex").raise_for_status()
        wait_job(api, first, "ready")
        chunks = api.get(f"/documents/{first}/chunks").raise_for_status().json()["items"]
        assert "15 minutes" in chunks[0]["content"]
        assert chunks[0]["id"] != history[-1]["sources"][0]["chunk_id"]
        print("Verified restored chat, worker publication and S3 reindex", flush=True)
        check_rights(target)
        check_background(target, api, path)
        rotate(target, api, credentials)
        # Login, S3, both workers and the provider work with the new secrets.
        check_ocr(api, path)


def free_port() -> str:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return str(server.getsockname()[1])


def prepare_environment(tag: str) -> None:
    """Ignore all inherited provider settings and local .env files."""
    for name in re.findall(r"\b[A-Z][A-Z0-9_]+\b", Path(COMPOSE).read_text(encoding="utf-8")):
        os.environ.pop(name, None)
    for name in SECRETS:
        os.environ[f"PROD_{name}"] = secrets.token_hex(24)
    os.environ.update(
        IMAGE_TAG=tag,
        API_PORT=free_port(),
        OPENAI_API_KEY="offline",
        MINIMAX_API_KEY="offline",
        OPENAI_BASE_URL="http://provider:8080/v1",
        MINIMAX_OPENAI_BASE_URL="http://provider:8080/v1",
        MINIMAX_ANTHROPIC_BASE_URL="http://provider:8080/anthropic",
    )


def compose_command(tree: Path, project: str, *files: str) -> list[str]:
    command = ["docker", "compose", "--env-file", ".env.example", "-p", project]
    for name in (COMPOSE, "tests/deployment/compose.yml", *files):
        command += ["-f", str(tree / name)]
    return command


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="Tag of the knowledgehub-ai image to check")
    prepare_environment(parser.parse_args().tag)
    prefix = f"kh-check-{uuid4().hex[:12]}"
    source = compose_command(Path(), prefix)
    target = compose_command(Path(), prefix + "-restore")
    with tempfile.TemporaryDirectory() as folder:
        try:
            exercise(source, target, Path(folder) / "snapshot.tar.gz")
        except Exception:
            for project in (source, target):
                run(project, "logs", "--tail", "30")
            raise
        finally:
            for project in (source, target):
                run(project, "down", "-v")


if __name__ == "__main__":
    main()
