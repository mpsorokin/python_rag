import logging
from http import HTTPStatus
from typing import BinaryIO, Protocol

from app.core.exceptions import AppError

logger = logging.getLogger(__name__)


class StorageUnavailableError(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "storage_unavailable"

    def __init__(self) -> None:
        super().__init__("File storage is temporarily unavailable")


class StoredFileNotFoundError(AppError):
    status_code = HTTPStatus.NOT_FOUND
    code = "file_not_found"

    def __init__(self) -> None:
        super().__init__("The original file was not found in storage")


class FileStorage(Protocol):
    async def put(self, key: str, file: BinaryIO) -> None: ...

    async def get(self, key: str) -> bytes: ...

    async def delete_prefix(self, prefix: str) -> None: ...


async def discard_files(storage: FileStorage, prefix: str) -> None:
    """Best-effort cleanup after the database has already forgotten the files."""
    try:
        await storage.delete_prefix(prefix)
    except StorageUnavailableError:
        logger.exception("file_cleanup_failed", extra={"prefix": prefix})
