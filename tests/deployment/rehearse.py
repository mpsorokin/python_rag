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


def exercise(source: list[str], target: list[str], archive: Path) -> None:
    run(source, "up", "-d", "--no-build", "--wait", "api")
    port = os.environ["API_PORT"]
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}/api/v1", timeout=30, trust_env=False
    ) as api:
        credentials = {"email": "worker@example.com", "password": secrets.token_hex(16)}
        api.post("/auth/register", json=credentials).raise_for_status()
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
        check_ocr(api, path)


def free_port() -> str:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return str(server.getsockname()[1])


def prepare_environment(tag: str) -> None:
    """Ignore all inherited provider settings and local .env files."""
    for name in re.findall(r"\b[A-Z][A-Z0-9_]+\b", Path(COMPOSE).read_text(encoding="utf-8")):
        os.environ.pop(name, None)
    for name in (
        "JWT_SECRET",
        "POSTGRES_PASSWORD",
        "REDIS_PASSWORD",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
    ):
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
