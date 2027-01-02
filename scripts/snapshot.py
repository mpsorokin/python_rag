"""Cold backup for the standalone production Compose stack. Run from the project root."""

import argparse
import hashlib
import subprocess
from pathlib import Path

# Only fixed commands run inside the network-isolated maintenance container.
BACKUP = """
test -f postgres/18/docker/PG_VERSION
test ! -e postgres/18/docker/postmaster.pid
test -n "$(ls -A s3)"
exec tar --sparse -czf - postgres s3 redis
"""
RESTORE = """
for dir in postgres s3 redis; do
    test -z "$(ls -A "$dir")" || { echo "Refusing non-empty $dir" >&2; exit 1; }
done
exec tar -xzpf - --numeric-owner
"""


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(compose: list[str], archive: Path, *, restore: bool) -> None:
    running = subprocess.check_output([*compose, "ps", "-q"])  # noqa: S603
    if running.strip():
        raise SystemExit("Stop the entire project with docker compose stop first")
    command = [*compose, "run", "--rm", "-T", "--no-deps", "archive", "sh", "-ec"]
    checksum = archive.with_name(archive.name + ".sha256")
    if restore:
        if checksum.read_text(encoding="ascii").strip() != digest(archive):
            raise SystemExit("Snapshot checksum mismatch")
        with archive.open("rb") as source:
            subprocess.run([*command, RESTORE], stdin=source, check=True)  # noqa: S603
    else:
        if checksum.exists():
            raise SystemExit("Choose a new snapshot name")
        with archive.open("xb") as target:
            subprocess.run([*command, BACKUP], stdout=target, check=True)  # noqa: S603
        with checksum.open("x", encoding="ascii") as output:
            output.write(digest(archive) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--env-file", default=".env.prod")
    parser.add_argument("--project", default="knowledgehub-prod")
    args = parser.parse_args()
    compose = [
        "docker",
        "compose",
        "--env-file",
        args.env_file,
        "-p",
        args.project,
        "-f",
        "docker-compose.prod.yml",
    ]
    snapshot(compose, args.archive, restore=args.operation == "restore")


if __name__ == "__main__":
    main()
