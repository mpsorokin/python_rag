"""Text cleanup shared by all loaders."""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import replace

from app.rag.loaders.base import Block

_LINE_BREAKS = re.compile(r"\r\n|[\r\v\f\x85\u2028\u2029]")
# Soft hyphens, zero-width characters, NUL and other controls. PostgreSQL rejects NUL and
# surrogates. Zero-width joiners stay because they change the meaning of a text.
_INVISIBLE = re.compile(
    "\u00ad\n?|[\u200b\u2060\ufeff\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff]"
)
_HYPHENATED = re.compile(r"(?<=[a-zа-яё])-\n(?=[a-zа-яё])")


def _clean(text: str) -> str:
    return unicodedata.normalize("NFC", _INVISIBLE.sub("", _LINE_BREAKS.sub("\n", text)))


def normalize_text(text: str) -> str:
    text = re.sub(r"[^\S\n]+", " ", _clean(text))
    text = re.sub(r" ?\n ?", "\n", text)
    text = _HYPHENATED.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def normalize_preformatted(text: str) -> str:
    return "\n".join(line.rstrip() for line in _clean(text).split("\n")).strip("\n")


def normalize_blocks(blocks: Iterable[Block]) -> list[Block]:
    """Clean every block and drop the empty ones."""
    result = []
    for block in blocks:
        clean = normalize_preformatted if block.kind == "pre" else normalize_text
        if text := clean(block.text):
            path = tuple(" ".join(normalize_text(title).split()) for title in block.section_path)
            result.append(replace(block, text=text, section_path=path))
    return result
