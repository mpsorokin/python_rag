from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from app.rag.errors import IngestionError
from app.rag.loaders import docx as docx_loader
from app.rag.loaders.base import Block, DocumentFormat
from app.rag.loaders.registry import LOADERS
from app.rag.normalization import normalize_blocks
from tests.files import make_docx, make_pdf


def load(file_format: DocumentFormat, data: bytes) -> list[Block]:
    return normalize_blocks(LOADERS[file_format](data))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1251", "koi8_r", "cp866"])
def test_text_encoding_detected(encoding: str) -> None:
    text = "Ошибка подключения к базе.\n\nПроверьте настройки сервера."
    blocks = load(DocumentFormat.TXT, text.encode(encoding))
    assert [block.text for block in blocks] == text.split("\n\n")


def test_damaged_utf8_is_not_mistaken_for_legacy_encoding() -> None:
    data = "Длинный текст на русском языке".encode() + b"\xd0"
    assert load(DocumentFormat.TXT, data)[0].text == "Длинный текст на русском языке\ufffd"


def test_markdown_keeps_sections_code_and_tables() -> None:
    source = """---
title: Guide
---
# Guide

Intro
text.

## Run `app`

```python
def main():

    return 1
```

| a | b |
|---|---|
| 1 | 2 |

# Other
- one
  - nested
"""
    blocks = load(DocumentFormat.MARKDOWN, source.encode())
    run = ("Guide", "Run app")
    assert blocks == [
        Block("title: Guide", kind="pre"),
        Block("# Guide", section_path=("Guide",), kind="heading"),
        Block("Intro\ntext.", section_path=("Guide",)),
        Block("## Run `app`", section_path=run, kind="heading"),
        Block("```python\ndef main():\n\n    return 1\n```", section_path=run, kind="pre"),
        Block("| a | b |\n|---|---|\n| 1 | 2 |", section_path=run, kind="pre"),
        Block("# Other", section_path=("Other",), kind="heading"),
        Block("- one\n  - nested", section_path=("Other",), kind="pre"),
    ]


def test_pdf_pages_without_running_headers() -> None:
    data = make_pdf(
        [[(40, "ACME report 2026"), (300, f"Body of page {n}"), (820, f"{n}")] for n in range(1, 5)]
    )
    assert load(DocumentFormat.PDF, data) == [
        Block(f"Body of page {n}", page=n) for n in range(1, 5)
    ]


def test_short_pdf_keeps_margin_text() -> None:
    data = make_pdf([[(40, "Title"), (300, "First")], [(40, "Title"), (300, "Second")]])
    texts = [block.text for block in load(DocumentFormat.PDF, data)]
    assert texts == ["Title", "First", "Title", "Second"]


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"%PDF-1.7\ngarbage", "corrupt_document"),
        (make_pdf([[]]), "no_text_layer"),
        (make_pdf([[(300, "Secret")]], password="x"), "encrypted_document"),
    ],
)
def test_unreadable_pdf_has_specific_error(data: bytes, code: str) -> None:
    with pytest.raises(IngestionError) as exc_info:
        load(DocumentFormat.PDF, data)
    assert exc_info.value.code == code


def test_docx_headings_and_tables() -> None:
    path = ("Руководство", "Установка")
    assert load(DocumentFormat.DOCX, make_docx()) == [
        Block("Руководство", section_path=path[:1], kind="heading"),
        Block("Установка", section_path=path, kind="heading"),
        Block("Запустите установщик.", section_path=path),
        Block("Порт | Сервис\n5432 | PostgreSQL", section_path=path, kind="pre"),
    ]


def test_docx_zip_bomb_and_damaged_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docx_loader, "MAX_UNPACKED_BYTES", 1024 * 1024)
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"\0" * (1024 * 1024 + 1))
    assert len(buffer.getvalue()) < 10_000
    for data, code in (
        (buffer.getvalue(), "document_too_large"),
        (make_docx()[:-100], "corrupt_document"),
    ):
        with pytest.raises(IngestionError) as exc_info:
            load(DocumentFormat.DOCX, data)
        assert exc_info.value.code == code


def test_html_visible_text_only() -> None:
    source = """<!doctype html><html><head><title>T</title><style>p{}</style></head><body>
    <nav>Menu</nav><!-- hidden --><h1>Guide</h1>
    <div>Before <b>bold</b><p>Para<br>graph</p>after</div>
    <script>alert(1)</script><pre>if x:
    y()</pre><table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
    </body></html>"""
    guide = ("Guide",)
    assert load(DocumentFormat.HTML, source.encode()) == [
        Block("Guide", section_path=guide, kind="heading"),
        Block("Before bold", section_path=guide),
        Block("Para\ngraph", section_path=guide),
        Block("after", section_path=guide),
        Block("if x:\n    y()", section_path=guide, kind="pre"),
        Block("A | B\n1 | 2", section_path=guide, kind="pre"),
    ]


def test_deeply_nested_html_does_not_overflow_the_stack() -> None:
    depth = 5000
    source = "<div>" * depth + "Deep" + "</div>" * depth
    assert [block.text for block in load(DocumentFormat.HTML, source.encode())] == ["Deep"]


def test_normalization() -> None:
    dirty = "Cafe\u0301\u00a0 \u00adbar\x00  \r\n\r\n\r\n\r\nперено-\nсы  строк"
    blocks = [Block(dirty), Block("\x00 \n"), Block("\n  a   b  \n\n", kind="pre")]
    assert [block.text for block in normalize_blocks(blocks)] == [
        "Café bar\n\nпереносы строк",
        "  a   b",
    ]
