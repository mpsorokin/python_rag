"""Reserve a response before generation, then finalize it in a short transaction."""

import asyncio
from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID

from fastapi import BackgroundTasks, Depends, Request
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import Session
from app.modules.conversations.memory import recent, summarize
from app.modules.conversations.models import ChatMessage, Conversation, MessageSource
from app.modules.conversations.repository import Chat, ChatNotFoundError
from app.modules.conversations.schemas import ChatAnswer
from app.modules.documents.models import Document, DocumentChunk
from app.modules.search.schemas import AskRequest, AskResponse, SearchFilters
from app.rag.pipeline import Emit, Pipeline, RagPipeline


@dataclass
class Turn:
    chat: Chat
    message_id: UUID
    question: AskRequest
    history: list[str]
    regenerate: bool
    pipeline: RagPipeline
    sessions: async_sessionmaker[AsyncSession]
    partial: list[str] = field(default_factory=list)

    async def run(self, emit: Emit | None = None) -> ChatAnswer:
        async def forward(name: str, data: dict[str, object]) -> None:
            if name == "token":
                self.partial.append(str(data["text"]))
            if emit:
                await emit(name, data)

        try:
            result = await self.pipeline.ask(
                self.chat.ctx,
                self.question,
                history=self.history,
                regenerate=self.regenerate,
                emit=forward if emit else None,
            )
            await self.finish(result.status, result)
        except (asyncio.CancelledError, ConnectionAbortedError):
            if emit is None:
                await asyncio.shield(self.cancel())
            # The streaming response owns cleanup even if cancelled before run() starts.
            raise
        except Exception:
            await self.finish("failed")
            raise
        return ChatAnswer(message_id=self.message_id, **result.model_dump())

    async def cancel(self) -> None:
        await self.finish("cancelled")

    async def finish(self, status: str, result: AskResponse | None = None) -> None:
        workspace_id = self.chat.ctx.workspace_id
        async with self.sessions.begin() as session:
            message = await session.scalar(
                select(ChatMessage)
                .where(
                    ChatMessage.id == self.message_id,
                    ChatMessage.workspace_id == workspace_id,
                    ChatMessage.status == "generating",
                )
                .with_for_update()
            )
            if message is None:
                return
            message.status = status
            message.content = result.answer if result else "".join(self.partial)
            if result is None:
                return
            message.usage = result.usage.model_dump()
            if self.regenerate:
                await session.execute(
                    update(Conversation)
                    .where(
                        Conversation.id == message.conversation_id,
                        Conversation.workspace_id == workspace_id,
                    )
                    .values(
                        summary=None,
                        summary_message_id=None,
                        summary_revision=Conversation.summary_revision + 1,
                    )
                )
            if not result.sources:
                return
            # Reindexing or deletion may already have removed the rows during generation.
            documents = set(
                await session.scalars(
                    select(Document.id)
                    .where(
                        Document.workspace_id == workspace_id,
                        Document.id.in_([s.document_id for s in result.sources]),
                    )
                    .with_for_update(read=True, key_share=True)
                )
            )
            chunks = set(
                await session.scalars(
                    select(DocumentChunk.id)
                    .where(
                        DocumentChunk.workspace_id == workspace_id,
                        DocumentChunk.id.in_([s.chunk_id for s in result.sources]),
                    )
                    .with_for_update(read=True, key_share=True)
                )
            )
            for source in result.sources:
                session.add(
                    MessageSource(
                        message_id=self.message_id,
                        document_id=source.document_id if source.document_id in documents else None,
                        chunk_id=source.chunk_id if source.chunk_id in chunks else None,
                        **source.model_dump(exclude={"document_id", "chunk_id"}),
                    )
                )


class ConversationService:
    def __init__(
        self,
        request: Request,
        session: Session,
        pipeline: Pipeline,
        background: BackgroundTasks,
    ) -> None:
        self.state = request.app.state
        self.session = session
        self.pipeline = pipeline
        self.background = background

    async def start(self, chat: Chat, question: AskRequest | ChatMessage) -> Turn:
        # Serialize position and variant allocation only, never provider calls.
        conversation = await self.session.scalar(
            select(Conversation)
            .where(
                Conversation.id == chat.conversation.id,
                Conversation.workspace_id == chat.ctx.workspace_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if conversation is None:
            raise ChatNotFoundError
        messages = chat.messages()
        if isinstance(question, ChatMessage):
            position = question.position
            original = await self.session.scalar(
                messages.where(ChatMessage.position == position - 1)
            )
            if original is None:
                raise ChatNotFoundError
            body = AskRequest(
                question=original.content, filters=SearchFilters.model_validate(original.filters)
            )
            previous = await self.session.scalar(
                messages.with_only_columns(func.max(ChatMessage.variant)).where(
                    ChatMessage.position == position
                )
            )
            variant = (previous or 0) + 1
        else:
            body = question
            last = await self.session.scalar(
                messages.with_only_columns(func.max(ChatMessage.position))
            )
            position, variant = (last or 0) + 2, 1
        self.pipeline.check_question(body)
        settings = self.state.settings
        window = settings.chat_history_messages
        history = await recent(self.session, chat, position - 1, window)
        if variant == 1:
            self.session.add(
                ChatMessage(
                    workspace_id=chat.ctx.workspace_id,
                    conversation_id=conversation.id,
                    position=position - 1,
                    role="user",
                    content=body.question,
                    status="sent",
                    filters=body.filters.model_dump(mode="json"),
                )
            )
        answer = ChatMessage(
            workspace_id=chat.ctx.workspace_id,
            conversation_id=conversation.id,
            position=position,
            variant=variant,
            role="assistant",
            content="",
            status="generating",
        )
        self.session.add(answer)
        await self.session.commit()
        sessions = self.state.session_factory
        if position > window and settings.token_budget.history:
            self.background.add_task(
                summarize,
                sessions,
                chat.ctx,
                conversation.id,
                position - window,
                settings,
                self.state.summarizer,
            )
        return Turn(chat, answer.id, body, history, variant > 1, self.pipeline, sessions)


Service = Annotated[ConversationService, Depends()]
