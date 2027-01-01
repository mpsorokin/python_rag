"""Versioned prompts. Changing a published text requires a new file, not an edit."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Prompt:
    version: str
    text: str


@lru_cache
def load_prompt(version: str) -> Prompt:
    path = Path(__file__).with_name(f"{version}.md")
    return Prompt(version, path.read_text(encoding="utf-8").strip())
