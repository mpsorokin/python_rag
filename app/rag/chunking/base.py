from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.rag.loaders.base import Block


class ChunkStrategy(StrEnum):
    FIXED = "fixed"
    SLIDING = "sliding"
    STRUCTURE = "structure"


@dataclass(frozen=True)
class Chunk:
    content: str
    token_count: int
    page: int | None = None
    page_end: int | None = None
    section_title: str | None = None


class Chunker(Protocol):
    """The same blocks always produce the same chunks."""

    def split(self, blocks: Sequence[Block]) -> Iterator[Chunk]: ...


def section_title(path: tuple[str, ...]) -> str | None:
    return " > ".join(path) or None
