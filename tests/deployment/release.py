"""Check, build and rehearse one commit. Write releases/<commit> only if every step passes.

uv run python -m tests.deployment.release HEAD --previous <commit of the running release>
"""

import argparse
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

from scripts.release_image import ARCHIVE, config_digest, docker, load
from scripts.snapshot import digest
from tests.deployment.rehearse import free_port

RELEASES = Path("releases")


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])  # noqa: S603, S607


def commit_id(ref: str) -> str:
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def export(commit: str, folder: Path) -> Path:
    """Take the committed files only, so local changes cannot reach the release."""
    with tarfile.open(fileobj=io.BytesIO(git("archive", commit))) as tar:
        tar.extractall(folder, filter="data")
    shutil.copy(folder / ".env.example", folder / ".env")
    return folder


def clean_environment(tree: Path) -> dict[str, str]:
    """Drop provider keys and other application settings of the developer's shell."""
    known = re.findall(r"^([A-Z_0-9]+)=", (tree / ".env").read_text(encoding="utf-8"), re.M)
    return {k: v for k, v in os.environ.items() if k not in {*known, "VIRTUAL_ENV"}}


def execute(tree: Path, env: dict[str, str], *command: str) -> str:
    """Print the output at the end, because several commands run at once."""
    result = subprocess.run(  # noqa: S603
        command,
        cwd=tree,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print("+", *command, "\n" + result.stdout, flush=True)
    result.check_returncode()
    return result.stdout


def check(tree: Path, env: dict[str, str]) -> dict[str, float]:
    """Run the full test suite on disposable PostgreSQL, Redis and S3."""
    ports = {name: free_port() for name in ("POSTGRES_PORT", "REDIS_PORT", "S3_PORT")}
    env = env | ports | {"S3_ENDPOINT_URL": f"http://127.0.0.1:{ports['S3_PORT']}"}
    run = partial(execute, tree, env)

    def steps(*commands: str) -> None:
        for command in commands:
            run("uv", "run", "--no-sync", *command.split())

    project = f"kh-release-{uuid4().hex[:12]}"
    compose = ("docker", "compose", "-p", project, "-f", "docker-compose.yml")
    try:
        run("uv", "sync", "--locked")
        run(*compose, "up", "-d", "--wait", "postgres", "redis", "s3")
        steps("python -m scripts.init_storage")
        run("uv", "run", "python", "-c", "import tiktoken; tiktoken.get_encoding('cl100k_base')")
        # Independent groups. The tests and the replay create databases of their own.
        groups = (
            ("ruff check .", "ruff format --check .", "mypy"),
            (
                "alembic upgrade head",
                "alembic downgrade base",
                "alembic upgrade head",
                "alembic check",
            ),
            ("pytest -q --cov --cov-report=",),
            ("python -m scripts.compare_queries datasets/eval/mini/query-plans.jsonl --check",),
        )
        with ThreadPoolExecutor() as pool:
            for job in [pool.submit(steps, *group) for group in groups]:
                job.result()
        coverage = {}
        for package in ("app/modules", "app/rag"):
            report = ("coverage", "report", f"--include={package}/*", "--fail-under=80")
            total = run("uv", "run", "--no-sync", *report, "--format=total")
            coverage[package] = float(total)
        return coverage
    finally:
        run(*compose, "down", "-v")


def build(tree: Path, commit: str) -> str:
    tag = f"knowledgehub-ai:{commit}"
    # An attestation would wrap the image in an index and change its digest.
    command = ["docker", "build", "--provenance=false", "-t", tag, str(tree)]
    subprocess.run(command, check=True)  # noqa: S603
    return tag


def previous_image(tree: Path, commit: str) -> str:
    """Prefer the released artifact. Build only a commit that was never released this way."""
    if (RELEASES / commit).is_dir():
        load(RELEASES / commit)
    elif not docker("images", "-q", f"knowledgehub-ai:{commit}"):
        build(tree, commit)
    return commit


def package(tree: Path, commit: str, previous: str, folder: Path) -> dict[str, Any]:
    tag = build(tree, commit)
    archive = folder / ARCHIVE
    with (
        subprocess.Popen(["docker", "save", tag], stdout=subprocess.PIPE) as save,  # noqa: S603, S607
        gzip.open(archive, "wb", compresslevel=1) as output,
    ):
        assert save.stdout
        shutil.copyfileobj(save.stdout, output, 1024 * 1024)
    if save.returncode:
        raise SystemExit("docker save failed")
    files = ["-f", str(tree / "docker-compose.prod.yml"), "-f"]
    files.append(str(tree / "docker-compose.proxy.yml"))
    settings = re.findall(r"\$\{(\w+):\?", "".join(Path(f).read_text("utf-8") for f in files[1::2]))
    config = subprocess.check_output(  # noqa: S603
        ["docker", "compose", *files, "config", "--format", "json"],  # noqa: S607
        env=os.environ | dict.fromkeys(settings, "unused") | {"IMAGE_TAG": commit},
    )
    images = {name: item["image"] for name, item in json.loads(config)["services"].items()}
    heads = docker("run", "--rm", "--network", "none", tag, "alembic", "heads")
    return {
        "commit": commit,
        "previous": previous,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "platform": docker("image", "inspect", "-f", "{{.Os}}/{{.Architecture}}", tag),
        "image": {
            "tag": tag,
            "id": docker("image", "inspect", "-f", "{{.Id}}", tag),
            "config": config_digest(archive),
            "archive_sha256": digest(archive),
        },
        "revision": heads.split()[0],
        "app": sorted(name for name, image in images.items() if image == tag),
        "services": {name: image for name, image in images.items() if image != tag},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", help="Commit to release")
    parser.add_argument("--previous", required=True, help="Commit of the release in production")
    args = parser.parse_args()
    commit, previous = commit_id(args.ref), commit_id(args.previous)
    target = RELEASES / commit
    if commit == previous or target.exists():
        raise SystemExit("This commit is already released")
    RELEASES.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        tree = export(commit, Path(temporary) / "new")
        old_tree = export(previous, Path(temporary) / "old")
        env = clean_environment(tree)
        coverage = check(tree, env)

        folder = Path(temporary) / "release"
        folder.mkdir()
        manifest = package(tree, commit, previous, folder)
        manifest_path = folder / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        # Rehearse the archive itself, not the image left in the local store.
        docker("image", "rm", manifest["image"]["tag"])
        load(folder)
        old_tag = previous_image(old_tree, previous)
        report = folder / "upgrade.json"
        rehearsals = (
            ("tests.deployment.rehearse", commit),
            ("tests.deployment.upgrade", str(folder), str(old_tree), old_tag, str(report)),
        )
        with ThreadPoolExecutor() as pool:
            python = ("uv", "run", "--no-sync", "python", "-m")
            for job in [pool.submit(execute, tree, env, *python, *args) for args in rehearsals]:
                job.result()
        manifest["coverage"] = coverage
        manifest["upgrade"] = json.loads(report.read_text(encoding="utf-8"))
        report.unlink()
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        shutil.copytree(folder, target)
    print(f"Released {target}")
    json.dump(manifest["upgrade"], sys.stdout, indent=2)


if __name__ == "__main__":
    main()
