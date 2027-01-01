import re
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import OpcError
from docx.table import Table
from lxml.etree import LxmlError

from app.rag.errors import IngestionError, corrupt_document
from app.rag.loaders.base import Block, BlockKind, SectionTracker

MAX_UNPACKED_BYTES = 100 * 1024 * 1024
_HEADING_STYLE = re.compile(r"heading (\d)", re.IGNORECASE)


def load_docx(data: bytes) -> list[Block]:
    try:
        with ZipFile(BytesIO(data)) as archive:
            # zipfile never yields more than the declared size, so the sum is a real bound.
            if sum(entry.file_size for entry in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise IngestionError(
                    "document_too_large", "The DOCX content is too large when unpacked"
                )
        return _extract_blocks(data)
    except (BadZipFile, OpcError, LxmlError, KeyError, ValueError) as exc:
        raise corrupt_document() from exc


def _extract_blocks(data: bytes) -> list[Block]:
    blocks: list[Block] = []
    sections = SectionTracker()
    for item in Document(BytesIO(data)).iter_inner_content():
        if isinstance(item, Table):
            blocks.append(Block(_table_text(item), section_path=sections.path, kind="pre"))
            continue
        style = item.style.name if item.style else None
        heading = _HEADING_STYLE.fullmatch(style or "")
        if heading and item.text.strip():
            sections.enter(int(heading[1]), item.text)
        kind: BlockKind = "heading" if heading else "text"
        blocks.append(Block(item.text, section_path=sections.path, kind=kind))
    return blocks


def _table_text(table: Table) -> str:
    rows = []
    for row in table.rows:
        # A merged cell is returned once for every column it covers.
        cells = list(dict.fromkeys(row.cells))
        rows.append(" | ".join(" ".join(cell.text.split()) for cell in cells))
    return "\n".join(rows)
