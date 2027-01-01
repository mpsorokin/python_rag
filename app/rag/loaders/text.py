import codecs
import re

from charset_normalizer import from_bytes

from app.rag.errors import corrupt_document
from app.rag.loaders.base import Block

_BOMS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
# Detection among all known encodings is unreliable for short Cyrillic texts.
_LEGACY_ENCODINGS = ["cp1251", "koi8_r", "cp866"]
_DETECTION_SAMPLE = 64 * 1024


def looks_like_text(head: bytes) -> bool:
    return head.startswith(tuple(bom for bom, _ in _BOMS)) or b"\0" not in head


def decode_text(data: bytes) -> str:
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            return data.decode(encoding, errors="replace")
    text = data.decode("utf-8", errors="replace")
    invalid = text.count("\ufffd")
    ascii_only = len(text.encode("ascii", errors="ignore"))
    # A few damaged bytes do not turn a UTF-8 file into a legacy one. In legacy Cyrillic
    # encodings almost every letter is invalid as UTF-8.
    if len(text) - ascii_only - invalid >= invalid * 10:
        return text
    guess = from_bytes(data[:_DETECTION_SAMPLE], cp_isolation=_LEGACY_ENCODINGS).best()
    if guess is None:
        raise corrupt_document()
    return data.decode(guess.encoding, errors="replace")


def load_text(data: bytes) -> list[Block]:
    text = decode_text(data).replace("\r\n", "\n").replace("\r", "\n")
    return [Block(paragraph) for paragraph in re.split(r"\n\s*\n", text)]
