"""Client for S3-compatible storage."""

from collections.abc import AsyncIterator, Iterator
from contextlib import AbstractAsyncContextManager, contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, BinaryIO

import aioboto3
from aiobotocore.config import AioConfig
from aiohttp import ClientConnectionError
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import StoreSettings
from app.providers.storage.base import StorageUnavailableError, StoredFileNotFoundError

if TYPE_CHECKING:
    from types_aiobotocore_s3 import S3Client
    from types_aiobotocore_s3.type_defs import ObjectIdentifierTypeDef


def create_s3_client(settings: StoreSettings) -> "AbstractAsyncContextManager[S3Client]":
    session = aioboto3.Session(
        aws_access_key_id=settings.s3_access_key.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        region_name=settings.s3_region,
    )
    return session.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        # Local storage has no per-bucket subdomains.
        config=AioConfig(
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


class S3FileStorage:
    def __init__(self, client: "S3Client", bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    async def put(self, key: str, file: BinaryIO) -> None:
        with _storage_errors():
            await self._client.put_object(Bucket=self._bucket, Key=key, Body=file)

    async def get(self, key: str) -> bytes:
        with _storage_errors():
            response = await self._client.get_object(Bucket=self._bucket, Key=key)
            async with response["Body"] as body:
                return await body.read()

    async def list_keys(
        self, prefix: str = "", *, before: datetime | None = None
    ) -> AsyncIterator[list[str]]:
        with _storage_errors():
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self._bucket, Prefix=prefix
            )
            async for page in pages:
                # A page holds at most 1000 keys, the limit of a single delete request.
                yield [
                    item["Key"]
                    for item in page.get("Contents", [])
                    if before is None or item["LastModified"] < before
                ]

    async def delete_keys(self, keys: list[str]) -> None:
        if not keys:
            return
        objects: list[ObjectIdentifierTypeDef] = [{"Key": key} for key in keys]
        with _storage_errors():
            result = await self._client.delete_objects(
                Bucket=self._bucket, Delete={"Objects": objects, "Quiet": True}
            )
            if result.get("Errors"):
                raise StorageUnavailableError

    async def delete_prefix(self, prefix: str) -> None:
        async for keys in self.list_keys(prefix):
            await self.delete_keys(keys)


@contextmanager
def _storage_errors() -> Iterator[None]:
    try:
        yield
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "NoSuchKey":
            raise StoredFileNotFoundError from exc
        raise StorageUnavailableError from exc
    except (BotoCoreError, ClientConnectionError, TimeoutError) as exc:
        raise StorageUnavailableError from exc
