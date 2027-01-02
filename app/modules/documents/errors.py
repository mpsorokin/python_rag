from http import HTTPStatus
from uuid import UUID

from app.core.exceptions import AppError


class DocumentNotFoundError(AppError):
    status_code = HTTPStatus.NOT_FOUND
    code = "document_not_found"

    def __init__(self) -> None:
        super().__init__("Document not found")


class DuplicateDocumentError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "duplicate_document"

    def __init__(self, document_id: UUID) -> None:
        super().__init__(
            "This file has already been uploaded to the workspace",
            details={"document_id": document_id},
        )


class QuotaExceededError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "quota_exceeded"

    def __init__(self, resource: str, limit: int) -> None:
        super().__init__(
            "The workspace has reached its storage quota. Delete documents to free space",
            details={"resource": resource, "limit": limit},
        )


class InvalidUploadError(AppError):
    code = "invalid_upload"


class FileTooLargeError(AppError):
    status_code = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    code = "file_too_large"

    def __init__(self) -> None:
        super().__init__("The file is larger than 25 MB")


class UnsupportedFileTypeError(AppError):
    status_code = HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    code = "unsupported_file_type"

    def __init__(self) -> None:
        super().__init__(
            "Supported formats are TXT, Markdown, PDF, DOCX, HTML, CSV, PNG and JPEG. Content must "
            "match the extension"
        )
