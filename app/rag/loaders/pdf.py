import re
import threading
from collections import Counter

import pymupdf

from app.rag.errors import IngestionError, corrupt_document
from app.rag.loaders.base import Block

# MuPDF is not thread-safe, and ingestion jobs run in worker threads.
_MUPDF_LOCK = threading.Lock()
_MARGIN = 0.12
_MIN_REPEATS = 3
_MIN_REPEAT_SHARE = 0.4


def load_pdf(data: bytes) -> list[Block]:
    with _MUPDF_LOCK:
        pages = _extract_pages(data)

    # Running headers and footers differ only in numbers and sit in the page margins.
    repeats = Counter(
        key for page in pages for key in {_margin_key(text) for text, edge in page if edge}
    )
    threshold = max(_MIN_REPEATS, len(pages) * _MIN_REPEAT_SHARE)
    return [
        Block(text, page=number)
        for number, page in enumerate(pages, start=1)
        for text, edge in page
        if not (edge and repeats[_margin_key(text)] >= threshold)
    ]


def load_ocr(data: bytes) -> list[Block]:
    """Run only on the OCR queue. Bound raster size before asking MuPDF to render."""
    blocks = []
    try:
        with _MUPDF_LOCK, pymupdf.open(stream=data) as document:
            if document.needs_pass:
                raise IngestionError("encrypted_document", "The PDF is password-protected")
            if len(document) > 100:
                raise IngestionError("ocr_limit", "OCR supports at most 100 pages")
            for number, page in enumerate(document, 1):
                rect = page.rect
                if max(rect.width, rect.height) > 5000 or rect.get_area() > 2_500_000:
                    raise IngestionError("ocr_limit", "Reduce the scan resolution")
                layer = page.get_textpage_ocr(language="eng+rus", dpi=180, full=True)
                blocks.append(Block(page.get_text(textpage=layer, sort=True), page=number))
    except (RuntimeError, ValueError, OSError) as exc:
        raise IngestionError("ocr_failed", "Check the scan and OCR language files") from exc
    return blocks


def _margin_key(text: str) -> str:
    return re.sub(r"\d+", "#", " ".join(text.split()))


def _extract_pages(data: bytes) -> list[list[tuple[str, bool]]]:
    """Text blocks of every page with a flag for blocks inside the top or bottom margin."""
    pymupdf.TOOLS.mupdf_display_errors(False)
    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise IngestionError("encrypted_document", "The PDF is password-protected")
            pages = [_page_blocks(page) for page in document]
    except RuntimeError as exc:
        raise corrupt_document() from exc
    if not pages:
        raise corrupt_document()
    if not any(text.strip() for page in pages for text, _ in page):
        raise IngestionError(
            "no_text_layer", "The PDF has no text layer. Scans without OCR are not supported"
        )
    return pages


def _page_blocks(page: pymupdf.Page) -> list[tuple[str, bool]]:
    top, bottom = page.rect.y0, page.rect.y1
    margin = (bottom - top) * _MARGIN
    return [
        (text, y1 <= top + margin or y0 >= bottom - margin)
        for _, y0, _, y1, text, _, block_type in page.get_text("blocks")
        if block_type == 0
    ]
