import inspect
from io import BytesIO
from typing import get_type_hints

import pytest

from app.modules.documents import repository
from app.modules.documents.errors import InvalidUploadError, UnsupportedFileTypeError
from app.modules.documents.uploads import clean_filename, detect_format
from app.modules.workspaces.dependencies import WorkspaceContext
from app.rag.loaders.base import DocumentFormat
from tests.files import make_docx, make_pdf


@pytest.mark.parametrize(
    ("filename", "data", "expected"),
    [
        ("a.txt", b"text", DocumentFormat.TXT),
        ("a.TXT", "текст".encode("utf-16"), DocumentFormat.TXT),
        ("README.md", b"# Title", DocumentFormat.MARKDOWN),
        ("a.htm", b"<p>x</p>", DocumentFormat.HTML),
        ("a.pdf", make_pdf([[]]), DocumentFormat.PDF),
        ("a.docx", make_docx(), DocumentFormat.DOCX),
    ],
)
def test_supported_formats(filename: str, data: bytes, expected: DocumentFormat) -> None:
    assert detect_format(BytesIO(data), filename) is expected


@pytest.mark.parametrize(
    ("filename", "data"),
    [
        ("a.exe", b"MZ"),
        ("noextension", b"text"),
        ("a.pdf", b"plain text"),
        ("a.txt", b"%PDF-1.7"),
        ("a.txt", b"GIF89a\x00\x01"),
        ("a.docx", b"PK\x03\x04broken"),
        ("a.docx", b"text"),
    ],
)
def test_content_must_match_extension(filename: str, data: bytes) -> None:
    with pytest.raises(UnsupportedFileTypeError):
        detect_format(BytesIO(data), filename)


def test_filename_is_reduced_to_a_safe_display_name() -> None:
    assert clean_filename("../../etc/passwd.txt") == "passwd.txt"
    assert clean_filename("C:\\docs\\отчёт\x00\n.pdf") == "отчёт.pdf"
    long_name = clean_filename("x" * 300 + ".pdf")
    assert len(long_name) == 255 and long_name.endswith(".pdf")
    for empty in ("", "  ", "dir/"):
        with pytest.raises(InvalidUploadError):
            clean_filename(empty)


def test_repository_requires_workspace_context() -> None:
    for name, method in inspect.getmembers(repository, inspect.isfunction):
        if method.__module__ == repository.__name__ and name != "_searchable":
            assert get_type_hints(method)["ctx"] is WorkspaceContext
