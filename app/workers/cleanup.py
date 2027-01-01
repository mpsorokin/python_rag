"""Only delete terminal, unpublished chunks and unreferenced uploads past their grace period."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.documents.models import (
    FINAL_STATUSES,
    Document,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
)
from app.providers.storage.s3 import S3FileStorage


def _upload_key(key: str) -> bool:
    parts = key.split("/")
    try:
        return len(parts) == 3 and all(str(UUID(part)) == part for part in parts)
    except ValueError:
        return False


async def cleanup(sessions: async_sessionmaker[AsyncSession], storage: S3FileStorage) -> None:
    async with sessions.begin() as session:
        stale = (
            select(IngestionJob.document_version_id)
            .join(Document, Document.id == IngestionJob.document_id)
            .where(
                IngestionJob.status.in_(FINAL_STATUSES),
                Document.current_version_id.is_distinct_from(IngestionJob.document_version_id),
            )
        )
        await session.execute(
            delete(DocumentChunk).where(DocumentChunk.document_version_id.in_(stale))
        )

    # Uploads precede their DB transaction. Reindexes can share the original key.
    cutoff = datetime.now(UTC) - timedelta(days=1)
    async for page in storage.list_keys(before=cutoff):
        keys = {key for key in page if _upload_key(key)}
        if not keys:
            continue
        async with sessions() as session:
            referenced = await session.scalars(
                select(DocumentVersion.storage_key).where(DocumentVersion.storage_key.in_(keys))
            )
            keys.difference_update(referenced)
        if keys:
            await storage.delete_keys(sorted(keys))
