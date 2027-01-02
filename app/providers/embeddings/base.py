from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from app.core.exceptions import AppError
from app.providers.recipients import NOT_ALLOWED, NOT_ALLOWED_MESSAGE


class EmbeddingError(AppError):
    status_code = 503
    code = "embedding_unavailable"


class TransientEmbeddingError(EmbeddingError):
    def __init__(self, retry_after: float = 0) -> None:
        super().__init__("Embedding provider temporarily unavailable")
        self.retry_after = retry_after


class ModelMismatchError(AppError):
    status_code = 409
    code = "embedding_model_mismatch"

    def __init__(self) -> None:
        super().__init__("The workspace must be reindexed for the configured embedding model")


@dataclass(frozen=True)
class EmbeddingBatch:
    vectors: list[list[float]]
    input_tokens: int | None


class EmbeddingRecipientError(EmbeddingError):
    """Only the owner of the workspace can help. Retrying does not."""

    status_code = 409
    code = NOT_ALLOWED

    def __init__(self) -> None:
        super().__init__(NOT_ALLOWED_MESSAGE)


class EmbeddingProvider(Protocol):
    """One provider request. The service handles scheduling, retries and metering."""

    model_name: str
    vendor: str
    dimensions: int = 1024
    max_batch: int
    max_input_tokens: int
    usd_per_million: Decimal

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return (await self.embed_documents(texts)).vectors

    async def embed_documents(self, texts: list[str]) -> EmbeddingBatch: ...

    async def embed_query(self, text: str) -> EmbeddingBatch: ...
