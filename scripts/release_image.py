"""Load a released image and compare the running project with its manifest.

Uses only the standard library and Docker, because a server has no project environment.
"""

import argparse
import json
import subprocess
import tarfile
from pathlib import Path
from typing import Any

from scripts.snapshot import digest

ARCHIVE = "image.tar.gz"
REVISION = (
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version"'
)


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True).strip()  # noqa: S603, S607


def config_digest(archive: Path) -> str:
    """Docker stores without containerd identify an image by its config, not its manifest."""
    with tarfile.open(archive) as tar:
        member = tar.extractfile("manifest.json")
        if member is None:
            raise SystemExit("The archive holds no image manifest")
        (image,) = json.load(member)
    return "sha256:" + Path(image["Config"]).name.removesuffix(".json")


def read_manifest(folder: Path) -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return manifest


def load(folder: Path) -> None:
    image = read_manifest(folder)["image"]
    if digest(folder / ARCHIVE) != image["archive_sha256"]:
        raise SystemExit("Image archive checksum mismatch")
    docker("load", "-i", str(folder / ARCHIVE))
    found = docker("image", "inspect", "-f", "{{.Id}}", image["tag"])
    if found not in (image["id"], image["config"]):
        raise SystemExit(f"Unexpected image digest {found}")


def revision(project: str) -> str:
    label = "label=com.docker.compose"
    service = docker(
        "ps", "-q", "-f", f"{label}.project={project}", "-f", f"{label}.service=postgres"
    )
    return docker("exec", service, "sh", "-c", REVISION)


def verify(manifest: dict[str, Any], project: str, *, rollback: bool = False) -> dict[str, Any]:
    """After an image rollback, init, the schema and the data services stay on the new release."""
    image, app = manifest["image"], set(manifest["app"])
    expected = app - {"init"} if rollback else app | set(manifest["services"])
    found: dict[str, tuple[str, str, bool, int]] = {}
    listing = docker("ps", "-aq", "-f", f"label=com.docker.compose.project={project}")
    for item in json.loads(docker("inspect", *listing.split())) if listing else []:
        labels, state = item["Config"]["Labels"], item["State"]
        if labels.get("com.docker.compose.oneoff") != "True":
            found[labels["com.docker.compose.service"]] = (
                item["Image"],
                item["Config"]["Image"],
                state["Running"],
                state["ExitCode"],
            )
    for service in sorted(expected - {"proxy"}):
        if service not in found:
            raise SystemExit(f"{service} has no container")
        image_id, reference, running, code = found[service]
        if service in app and image_id not in (image["id"], image["config"]):
            raise SystemExit(f"{service} runs another image: {image_id}")
        if service not in app and reference != manifest["services"][service]:
            raise SystemExit(f"{service} runs another image: {reference}")
        if (code != 0) if service == "init" else not running:
            raise SystemExit(f"{service} is not healthy, exit code {code}")
    schema = revision(project)
    if not rollback and schema != manifest["revision"]:
        raise SystemExit(f"Schema {schema} instead of {manifest['revision']}")
    return {"commit": manifest["commit"], "image": image["id"], "schema": schema}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("load").add_argument("folder", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("folder", type=Path)
    check.add_argument("--project", default="knowledgehub-prod")
    check.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if args.command == "load":
        load(args.folder)
    else:
        print(json.dumps(verify(read_manifest(args.folder), args.project, rollback=args.rollback)))


if __name__ == "__main__":
    main()
