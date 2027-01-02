"""Publish the small, bundled Markdown corpus atomically into a memberless workspace."""

from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents.models import Document, DocumentChunk, DocumentVersion
from app.modules.evaluations.config import DATASET, Question
from app.modules.evaluations.meter import Meter
from app.modules.workspaces.models import Workspace
from app.modules.workspaces.schemas import WorkspaceSettings
from app.rag.chunking.registry import create_chunker
from app.rag.embeddings import EmbeddingService
from app.rag.evaluation import supports
from app.rag.loaders.base import DocumentFormat
from app.rag.loaders.registry import LOADERS
from app.rag.normalization import normalize_blocks


async def clear_index(session: AsyncSession, run_id: UUID) -> None:
    await session.execute(
        delete(Workspace).where(Workspace.id == run_id, Workspace.name == "evaluation-index")
    )


async def prepare(meter: Meter, settings: WorkspaceSettings, embeddings: EmbeddingService) -> None:
    run_id = meter.run.id
    async with meter.sessions.begin() as session:
        await meter.renew(session)
        workspace = await session.get(Workspace, run_id)
        if workspace:
            previous = WorkspaceSettings.model_validate(workspace.settings)
            if (previous.chunk_strategy, previous.chunk_size, previous.chunk_overlap) == (
                settings.chunk_strategy,
                settings.chunk_size,
                settings.chunk_overlap,
            ):
                workspace.settings = settings.model_dump(mode="json")
                return

    chunker = create_chunker(settings.chunk_strategy, settings.chunk_size, settings.chunk_overlap)
    files = {p.name: p.read_bytes() for p in sorted(DATASET.glob("corpus/*.md"))}
    markdown = LOADERS[DocumentFormat.MARKDOWN]
    chunks = {
        name: list(chunker.split(normalize_blocks(markdown(data)))) for name, data in files.items()
    }
    texts = [chunk.content for group in chunks.values() for chunk in group]
    vectors = iter(await embeddings.embed_documents(run_id, texts))
    async with meter.sessions.begin() as session:
        await meter.renew(session)
        await clear_index(session, run_id)
        session.add(
            Workspace(
                id=run_id,
                name="evaluation-index",
                embedding_model=embeddings.model_name,
                settings=settings.model_dump(mode="json"),
            )
        )
        await session.flush()
        for name, data in files.items():
            doc = Document(
                workspace_id=run_id,
                filename=name,
                format=DocumentFormat.MARKDOWN,
                size_bytes=len(data),
                sha256=sha256(data).hexdigest(),
            )
            session.add(doc)
            await session.flush()
            version = DocumentVersion(
                workspace_id=run_id,
                document_id=doc.id,
                number=1,
                storage_key=f"eval/v1/{name}",
                chunk_strategy=settings.chunk_strategy,
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )
            session.add(version)
            await session.flush()
            doc.current_version_id = version.id
            for i, chunk in enumerate(chunks[name]):
                session.add(
                    DocumentChunk(
                        workspace_id=run_id,
                        document_id=doc.id,
                        document_version_id=version.id,
                        chunk_index=i,
                        content=chunk.content,
                        section_title=chunk.section_title,
                        token_count=chunk.token_count,
                        embedding=next(vectors),
                        embedding_model=embeddings.model_name,
                    )
                )


async def matches(meter: Meter, questions: list[Question]) -> dict[str, list[set[UUID]]]:
    async with meter.sessions() as session:
        rows = (
            await session.execute(
                select(Document.filename, DocumentChunk.id, DocumentChunk.content)
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(DocumentChunk.workspace_id == meter.run.id)
            )
        ).all()
    return {
        q.id: [{r.id for r in rows if supports(ev, r.filename, r.content)} for ev in q.evidence]
        for q in questions
    }
