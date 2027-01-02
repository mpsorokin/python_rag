import io
import json
import tarfile
from pathlib import Path
from typing import Any

import pytest

from scripts import release_image
from scripts.snapshot import digest

ID, CONFIG = "sha256:" + "a" * 64, "sha256:" + "b" * 64
MANIFEST: dict[str, Any] = {
    "commit": "c0ffee",
    "image": {"tag": "knowledgehub-ai:c0ffee", "id": ID, "config": CONFIG},
    "revision": "0011",
    "app": ["api", "init"],
    "services": {"postgres": "pg@sha256:1", "proxy": "caddy@sha256:2"},
}


def write_release(folder: Path) -> None:
    with tarfile.open(folder / release_image.ARCHIVE, "w:gz") as tar:
        data = json.dumps([{"Config": "blobs/sha256/" + "b" * 64}]).encode()
        member = tarfile.TarInfo("manifest.json")
        member.size = len(data)
        tar.addfile(member, io.BytesIO(data))
    image = MANIFEST["image"] | {"archive_sha256": digest(folder / release_image.ARCHIVE)}
    (folder / "manifest.json").write_text(json.dumps(MANIFEST | {"image": image}))


@pytest.mark.parametrize("found", [ID, CONFIG, "sha256:other"])
def test_load_checks_the_image(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, found: str) -> None:
    write_release(tmp_path)
    assert release_image.config_digest(tmp_path / release_image.ARCHIVE) == CONFIG
    monkeypatch.setattr(release_image, "docker", lambda *_: found)
    if found in (ID, CONFIG):
        release_image.load(tmp_path)
    else:
        with pytest.raises(SystemExit, match="digest"):
            release_image.load(tmp_path)


def test_load_rejects_a_changed_archive(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    write_release(tmp_path)
    with (tmp_path / release_image.ARCHIVE).open("ab") as archive:
        archive.write(b"x")
    monkeypatch.setattr(release_image, "docker", lambda *_: pytest.fail("Docker was called"))
    with pytest.raises(SystemExit, match="checksum"):
        release_image.load(tmp_path)


def container(service: str, image: str, **state: object) -> dict[str, Any]:
    return {
        "Image": image,
        "Config": {"Image": image, "Labels": {"com.docker.compose.service": service}},
        "State": {"Running": True, "ExitCode": 0} | state,
    }


@pytest.mark.parametrize(
    ("change", "schema", "problem"),
    [
        ({}, "0011", None),
        ({"api": container("api", "sha256:other")}, "0011", "api runs another image"),
        ({"init": container("init", "sha256:other")}, "0011", "init runs another image"),
        ({"init": container("init", ID, ExitCode=1)}, "0011", "init is not healthy"),
        ({"api": container("api", ID, Running=False)}, "0011", "api is not healthy"),
        ({"postgres": container("postgres", "pg@sha256:9")}, "0011", "postgres runs another"),
        ({"api": None}, "0011", "api has no container"),
        ({}, "0010", "Schema 0010"),
    ],
)
def test_verify_compares_containers_with_the_manifest(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], schema: str, problem: str | None
) -> None:
    running = {
        "api": container("api", ID),
        "init": container("init", CONFIG, Running=False),
        "postgres": container("postgres", "pg@sha256:1"),
    } | change
    answers = {"ps": "1 2 3", "inspect": json.dumps([c for c in running.values() if c])}
    monkeypatch.setattr(release_image, "docker", lambda command, *_: answers[command])
    monkeypatch.setattr(release_image, "revision", lambda _: schema)
    if problem is None:
        assert release_image.verify(MANIFEST, "project")["schema"] == "0011"
    else:
        with pytest.raises(SystemExit, match=problem):
            release_image.verify(MANIFEST, "project")
