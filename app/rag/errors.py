from app.core.exceptions import AppError


class IngestionError(AppError):
    """A permanent failure whose code and message are stored in the job for the user."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def corrupt_document() -> IngestionError:
    return IngestionError("corrupt_document", "The file is damaged and could not be read")
