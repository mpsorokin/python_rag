"""Клиент S3-совместимого хранилища."""

from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING

import aioboto3
from aiobotocore.config import AioConfig

from app.core.config import Settings

if TYPE_CHECKING:
    from types_aiobotocore_s3 import S3Client


def create_s3_client(settings: Settings) -> "AbstractAsyncContextManager[S3Client]":
    session = aioboto3.Session(
        aws_access_key_id=settings.s3_access_key.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        region_name=settings.s3_region,
    )
    return session.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        # path: у локального хранилища нет поддомена для каждого bucket.
        config=AioConfig(
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
