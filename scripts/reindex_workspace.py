"""Operator command to backfill or switch a workspace to the configured model."""

import argparse
import asyncio
from uuid import UUID

import httpx

from app.core.config import get_settings
from app.db.session import create_engine, create_session_factory
from app.providers.storage.s3 import S3FileStorage, create_s3_client
from app.rag.embeddings import create_embeddings
from app.rag.reindex import reindex_workspace


async def run(workspace_id: UUID) -> None:
    settings = get_settings()
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    try:
        async with (
            create_s3_client(settings) as s3,
            httpx.AsyncClient(timeout=settings.embedding_timeout_seconds) as client,
        ):
            embeddings = create_embeddings(settings, client, sessions)
            storage = S3FileStorage(s3, settings.s3_bucket)
            count = await reindex_workspace(sessions, workspace_id, storage, embeddings)
            print(f"Published {count} documents using {embeddings.model_name}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace_id", type=UUID)
    asyncio.run(run(parser.parse_args().workspace_id))
