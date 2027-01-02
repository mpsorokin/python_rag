"""Create the storage bucket if missing. Safe to run repeatedly."""

import asyncio
import logging

from app.core.config import get_init_settings
from app.core.logging import configure_logging
from app.providers.storage.s3 import create_s3_client

logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_init_settings()
    configure_logging(settings.log_level)
    async with create_s3_client(settings) as s3:
        buckets = await s3.list_buckets()
        if any(b.get("Name") == settings.s3_bucket for b in buckets.get("Buckets", [])):
            logger.info("bucket_exists", extra={"bucket": settings.s3_bucket})
            return
        await s3.create_bucket(Bucket=settings.s3_bucket)
        logger.info("bucket_created", extra={"bucket": settings.s3_bucket})


if __name__ == "__main__":
    asyncio.run(main())
