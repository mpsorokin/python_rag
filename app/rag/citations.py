"""Check what the model claims about its sources."""

import re
from collections.abc import Collection
from dataclasses import dataclass

REFUSAL_MARKER = "INSUFFICIENT_CONTEXT"

_LEADING_MARKER = re.compile(rf"^[\s*_`]*{REFUSAL_MARKER}[\s*_`:;,.\-–—]*")
# Brackets inside code are indexes, not citations. Models also write lists such as [1, 2].
_CITATION = re.compile(
    r"(?P<code>```.*?(?:```|\Z)|`[^`\n]+`)"
    r"|(?P<space>[ \t]*)\[(?P<ids>\d+(?:\s*,\s*\d+)*)\]",
    re.DOTALL,
)


@dataclass(frozen=True)
class CheckedAnswer:
    text: str
    cited: list[int]
    total: int
    invalid: int

    @property
    def invalid_ratio(self) -> float:
        return self.invalid / self.total if self.total else 0.0


def split_refusal(text: str) -> tuple[bool, str]:
    """Detect the service marker and remove it from the visible text."""
    visible, found = _LEADING_MARKER.subn("", text)
    return bool(found), visible.replace(REFUSAL_MARKER, "").strip()


def check_citations(text: str, source_ids: Collection[int]) -> CheckedAnswer:
    """Keep only citations of sources that were in the context."""
    cited: set[int] = set()
    total = invalid = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal total, invalid
        if match["code"] is not None:
            return match[0]
        ids = [int(value) for value in match["ids"].split(",")]
        known = [value for value in ids if value in source_ids]
        total += len(ids)
        invalid += len(ids) - len(known)
        cited.update(known)
        return match["space"] + "".join(f"[{value}]" for value in known) if known else ""

    checked = _CITATION.sub(replace, text).strip()
    return CheckedAnswer(checked, sorted(cited), total, invalid)
