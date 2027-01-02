"""Download pinned GGUF weights. No company documents or API keys leave the machine."""

import hashlib
from pathlib import Path

import httpx

ROOT = Path(__file__).parent / ".local" / "models"
FILES = [
    (
        "Qwen/Qwen3-Embedding-0.6B-GGUF",
        "370f27d7550e0def9b39c1f16d3fbaa13aa67728",
        "Qwen3-Embedding-0.6B-Q8_0.gguf",
        "06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439",
    ),
    (
        "unsloth/Qwen3-4B-Instruct-2507-GGUF",
        "a06e946bb6b655725eafa393f4a9745d460374c9",
        "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597",
    ),
]


def download(repo, commit, file, checksum):
    path = ROOT / file
    if not path.exists():
        part = path.with_suffix(".part")
        url = f"https://huggingface.co/{repo}/resolve/{commit}/{file}"
        n = part.stat().st_size if part.exists() else 0
        with httpx.stream(
            "GET",
            url,
            headers={"Range": f"bytes={n}-"} if n else {},
            follow_redirects=True,
            timeout=120,
        ) as r:
            if r.status_code not in (200, 206):
                raise RuntimeError(f"Download failed for {file} HTTP {r.status_code}")
            with part.open("ab" if r.status_code == 206 else "wb") as out:
                for block in r.iter_bytes(2**20):
                    out.write(block)
        path = part
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != checksum:
            raise RuntimeError(f"Checksum mismatch: {path}")
    if path.suffix == ".part":
        path.rename(ROOT / file)
    print("Verified", file, flush=True)


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True, parents=True)
    for row in FILES:
        download(*row)
