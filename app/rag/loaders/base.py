from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol


class DocumentFormat(StrEnum):
    TXT = "txt"
    MARKDOWN = "markdown"
    PDF = "pdf"
    DOCX = "docx"
    HTML = "html"
    CSV = "csv"
    PDF_OCR = "pdf_ocr"
    PNG = "png"
    JPEG = "jpeg"

    @property
    def requires_ocr(self) -> bool:
        return self in (self.PDF_OCR, self.PNG, self.JPEG)


# Whitespace is significant in "pre" blocks: code, tables and nested lists.
BlockKind = Literal["text", "heading", "pre"]


@dataclass(frozen=True)
class Block:
    """A paragraph, heading, table or code listing in reading order."""

    text: str
    page: int | None = None
    section_path: tuple[str, ...] = ()
    kind: BlockKind = "text"


class DocumentLoader(Protocol):
    """Loaders are synchronous and CPU-bound. Run them outside the event loop."""

    def __call__(self, data: bytes) -> list[Block]: ...


class SectionTracker:
    """Path of headings above the current position."""

    def __init__(self) -> None:
        self._stack: list[tuple[int, str]] = []

    def enter(self, level: int, title: str) -> None:
        while self._stack and self._stack[-1][0] >= level:
            self._stack.pop()
        self._stack.append((level, title))

    @property
    def path(self) -> tuple[str, ...]:
        return tuple(title for _, title in self._stack)
