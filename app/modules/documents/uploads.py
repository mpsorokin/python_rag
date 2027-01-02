"""Receive one multipart file without trusting its size, name or declared type."""

import asyncio
import hashlib
import re
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile

from fastapi import Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from app.modules.documents.errors import (
    FileTooLargeError,
    InvalidUploadError,
    UnsupportedFileTypeError,
)
from app.rag.loaders.base import DocumentFormat
from app.rag.loaders.text import looks_like_text

MAX_FILE_BYTES = 25 * 1024 * 1024
# Boundaries and part headers around the file.
MULTIPART_OVERHEAD = 64 * 1024
_HEAD_BYTES = 8 * 1024
_EXTENSIONS = {
    ".txt": DocumentFormat.TXT,
    ".md": DocumentFormat.MARKDOWN,
    ".markdown": DocumentFormat.MARKDOWN,
    ".pdf": DocumentFormat.PDF,
    ".docx": DocumentFormat.DOCX,
    ".html": DocumentFormat.HTML,
    ".htm": DocumentFormat.HTML,
    ".csv": DocumentFormat.CSV,
    ".png": DocumentFormat.PNG,
    ".jpeg": DocumentFormat.JPEG,
    ".jpg": DocumentFormat.JPEG,
}


@dataclass(frozen=True)
class IncomingFile:
    filename: str
    format: DocumentFormat
    size: int
    sha256: str
    file: BinaryIO


@asynccontextmanager
async def receive_file(request: Request) -> AsyncIterator[IncomingFile]:
    """Parse the body manually: FastAPI would store it all before checking access or size."""
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise InvalidUploadError("Expected multipart/form-data with a file in the 'file' field")
    parser = MultiPartParser(request.headers, _limited(request), max_files=1, max_fields=0)
    try:
        form = await parser.parse()
    except MultiPartException as exc:
        raise InvalidUploadError("Expected exactly one file in the 'file' field") from exc
    except ClientDisconnect as exc:
        raise InvalidUploadError("The upload was interrupted") from exc
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise InvalidUploadError("Expected exactly one file in the 'file' field")
        size = upload.size or 0
        if size > MAX_FILE_BYTES:
            raise FileTooLargeError
        if size == 0:
            raise InvalidUploadError("The file is empty")
        filename = clean_filename(upload.filename or "")
        file_format, sha256 = await asyncio.to_thread(_inspect, upload.file, filename)
        yield IncomingFile(filename, file_format, size, sha256, upload.file)
    finally:
        await form.close()


async def _limited(request: Request) -> AsyncGenerator[bytes, None]:
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_FILE_BYTES + MULTIPART_OVERHEAD:
            raise FileTooLargeError
        yield chunk


def clean_filename(raw: str) -> str:
    """Display name only. It never becomes a part of a path or a storage key."""
    name = re.split(r"[/\\]", raw)[-1]
    name = "".join(char for char in name if char.isprintable()).strip()
    suffix = PurePosixPath(name).suffix[:16]
    name = name[: 255 - len(suffix)].removesuffix(suffix) + suffix
    if not name:
        raise InvalidUploadError("The file has no name")
    return name


def _inspect(file: BinaryIO, filename: str) -> tuple[DocumentFormat, str]:
    file_format = detect_format(file, filename)
    file.seek(0)
    digest = hashlib.sha256()
    while block := file.read(1024 * 1024):
        digest.update(block)
    file.seek(0)
    return file_format, digest.hexdigest()


def detect_format(file: BinaryIO, filename: str) -> DocumentFormat:
    """The extension selects a format, and the content has to confirm it."""
    file_format = _EXTENSIONS.get(PurePosixPath(filename).suffix.lower())
    head = file.read(_HEAD_BYTES)
    match file_format:
        case None:
            matches = False
        case DocumentFormat.PDF:
            matches = b"%PDF-" in head[:1024]
        case DocumentFormat.DOCX:
            matches = head.startswith(b"PK") and _is_docx(file)
        case DocumentFormat.PNG:
            matches = head.startswith(b"\x89PNG\r\n\x1a\n")
        case DocumentFormat.JPEG:
            matches = head.startswith(b"\xff\xd8\xff")
        case _:
            matches = looks_like_text(head) and not head.startswith((b"%PDF-", b"PK\x03\x04"))
    if file_format is None or not matches:
        raise UnsupportedFileTypeError
    return file_format


def _is_docx(file: BinaryIO) -> bool:
    try:
        with ZipFile(file) as archive:
            return "word/document.xml" in archive.namelist()
    except BadZipFile:
        return False
