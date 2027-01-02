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


_PARTIAL_IDS = re.compile(r"[ \t]*\[[\d,\s]*$")
_MARKER_PREFIXES = tuple(REFUSAL_MARKER[:i] for i in range(1, len(REFUSAL_MARKER)))


class TokenBuffer:
    """Keep ambiguous suffixes until the next delta. The full answer is checked at EOF."""

    def __init__(self, source_ids: Collection[int]) -> None:
        self._ids = source_ids
        self._pending = ""
        self._leading = True
        self._code = ""

    def feed(self, delta: str) -> str:
        text = self._pending + delta
        if self._leading:
            prefix = text.lstrip(" \t\r\n*_`")
            if REFUSAL_MARKER.startswith(prefix):
                self._pending = text
                return ""
            refused, visible = split_refusal(text)
            if refused:
                self._ids = ()
                if not visible:
                    self._pending = text
                    return ""
                text = _LEADING_MARKER.sub("", text)
            self._leading = False

        text = text.replace(REFUSAL_MARKER, "")
        end = len(text.rstrip())
        for marker in _MARKER_PREFIXES:
            if text.endswith(marker):
                end = len(text) - len(marker)
                break
        if match := _PARTIAL_IDS.search(text[:end]):
            end = match.start()
        # A backtick can still become a fenced code block.
        if text[:end].endswith("`"):
            end = len(text[:end].rstrip("`"))
        self._pending = text[end:]
        parts = re.split(r"(```|`|\n)", text[:end])
        for i, part in enumerate(parts):
            if part in {"`", "```"}:
                if self._code in {"", part}:
                    self._code = "" if self._code else part
            elif part == "\n" and self._code == "`":
                self._code = ""
            elif not self._code and "[" in part:
                # Sentinels preserve spaces at both edges of an incremental fragment.
                parts[i] = check_citations("." + part + ".", self._ids).text[1:-1]
        return "".join(parts)
