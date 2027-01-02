from abc import abstractmethod
from decimal import Decimal
from hashlib import shake_256
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, SecretStr, ValidationError

from app.core.config import Settings
from app.providers.embeddings.base import EmbeddingBatch, EmbeddingError, EmbeddingProvider
from app.providers.recipients import LOCAL, Recipient

type InputType = Literal["document", "query"]


class _Item(BaseModel):
    model_config = ConfigDict(strict=True)
    index: int
    embedding: list[FiniteFloat]


class _Usage(BaseModel):
    total_tokens: int = Field(ge=0, strict=True)


class _Response(BaseModel):
    model: str
    data: list[_Item]
    usage: _Usage


class _HTTPProvider(EmbeddingProvider):
    url: str

    def __init__(self, client: httpx.AsyncClient, api_key: SecretStr) -> None:
        self._client = client
        self._key = api_key

    async def embed_documents(self, texts: list[str]) -> EmbeddingBatch:
        return await self._request(texts, "document")

    async def embed_query(self, text: str) -> EmbeddingBatch:
        return await self._request([text], "query")

    @abstractmethod
    def _options(self, kind: InputType) -> dict[str, object]: ...

    async def _request(self, texts: list[str], kind: InputType) -> EmbeddingBatch:
        key = self._key.get_secret_value().strip()
        if not key:
            raise EmbeddingError("No API key configured for the embedding provider")
        response = await self._client.post(
            self.url,
            headers={"Authorization": f"Bearer {key}"},
            json={"model": self.model_name, "input": texts, **self._options(kind)},
        )
        response.raise_for_status()
        try:
            result = _Response.model_validate_json(response.content)
        except ValidationError:
            raise EmbeddingError("Invalid embedding response") from None
        ordered = sorted(result.data, key=lambda item: item.index)
        if (
            result.model != self.model_name
            or len(ordered) != len(texts)
            or any(
                item.index != i or len(item.embedding) != self.dimensions or not any(item.embedding)
                for i, item in enumerate(ordered)
            )
        ):
            raise EmbeddingError("Unexpected embedding model, vector or index")
        return EmbeddingBatch([item.embedding for item in ordered], result.usage.total_tokens)


class OpenAIEmbeddingProvider(_HTTPProvider):
    url = "https://api.openai.com/v1/embeddings"
    model_name = "text-embedding-3-small"
    vendor = Recipient.OPENAI
    max_batch = 2048
    max_input_tokens = 8192
    usd_per_million = Decimal("0.02")

    def _options(self, kind: InputType) -> dict[str, object]:
        return {"dimensions": self.dimensions, "encoding_format": "float"}


class VoyageEmbeddingProvider(_HTTPProvider):
    url = "https://api.voyageai.com/v1/embeddings"
    model_name = "voyage-4"
    vendor = Recipient.VOYAGE
    max_batch = 1000
    max_input_tokens = 32_000
    usd_per_million = Decimal("0.06")

    def _options(self, kind: InputType) -> dict[str, object]:
        return {"output_dimension": self.dimensions, "input_type": kind, "truncation": False}


class LocalQwenProvider(_HTTPProvider):
    """The dedicated development network exposes no model port on the host."""

    url = "http://orbita-embed:8080/v1/embeddings"
    model_name = "Qwen3-Embedding-0.6B-Q8_0"
    vendor = LOCAL
    max_batch = 8
    max_input_tokens = 4096
    usd_per_million = Decimal(0)

    def _options(self, kind: InputType) -> dict[str, object]:
        return {"encoding_format": "float"}

    async def embed_query(self, text: str) -> EmbeddingBatch:
        instruction = "Retrieve company documents that answer the question"
        return await super().embed_query(f"Instruct: {instruction}\nQuery: {text}")


class FakeEmbeddingProvider(EmbeddingProvider):
    """Identical strings match. These vectors carry no semantic information."""

    model_name = "fake-shake256"
    vendor = LOCAL
    max_batch = 128
    max_input_tokens = 8192
    usd_per_million = Decimal(0)

    async def embed_documents(self, texts: list[str]) -> EmbeddingBatch:
        vectors = [
            [(byte - 127.5) / 128 for byte in shake_256(text.encode()).digest(self.dimensions)]
            for text in texts
        ]
        return EmbeddingBatch(vectors, None)

    async def embed_query(self, text: str) -> EmbeddingBatch:
        return await self.embed_documents([text])


def create_provider(settings: Settings, client: httpx.AsyncClient) -> EmbeddingProvider:
    match settings.embedding_provider:
        case "local":
            return LocalQwenProvider(client, SecretStr("local"))
        case "openai":
            provider = OpenAIEmbeddingProvider(client, settings.openai_api_key)
            provider.url = settings.openai_base_url.rstrip("/") + "/embeddings"
            return provider
        case "voyage":
            return VoyageEmbeddingProvider(client, settings.voyage_api_key)
        case "fake":
            return FakeEmbeddingProvider()
