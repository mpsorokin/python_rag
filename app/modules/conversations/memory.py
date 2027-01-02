"""Incremental, best-effort summaries. Never keep a connection during model I/O."""

import logging
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.conversations.models import ChatMessage, Conversation
from app.modules.conversations.repository import Chat, history_query
from app.modules.workspaces.dependencies import WorkspaceContext
from app.providers.llm.base import GenerationOptions, Message, StopReason
from app.rag.generation import LLMService
from app.rag.history import history_blocks
from app.rag.prompts import load_prompt
from app.rag.tokens import estimate_tokens

logger = logging.getLogger(__name__)


def _message(row: ChatMessage) -> Message:
    return Message(
        "user" if row.role == "user" else "assistant", row.reviewed_content or row.content
    )


async def _cursor(session: AsyncSession, chat: Chat) -> int:
    if chat.conversation.summary_message_id is None:
        return 0
    return (
        await session.scalar(
            select(ChatMessage.position).where(
                ChatMessage.id == chat.conversation.summary_message_id,
                ChatMessage.conversation_id == chat.conversation.id,
            )
        )
        or 0
    )


async def recent(session: AsyncSession, chat: Chat, before: int, window: int) -> list[str]:
    cursor = await _cursor(session, chat)
    # Regenerating an early answer must not give it information from its own future.
    if cursor >= before:
        cursor = 0
    rows = (
        await session.scalars(
            history_query(chat, newest=True)
            .where(ChatMessage.position > cursor, ChatMessage.position < before)
            .limit(window)
        )
    ).all()
    return history_blocks(
        [_message(row) for row in reversed(rows)],
        chat.conversation.summary if cursor else None,
        window,
    )


async def summarize(
    sessions: async_sessionmaker[AsyncSession],
    ctx: WorkspaceContext,
    conversation_id: UUID,
    through: int,
    settings: Settings,
    llm: LLMService,
) -> None:
    try:
        async with sessions() as session:
            conversation = await session.scalar(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.workspace_id == ctx.workspace_id,
                )
            )
            if conversation is None:
                return
            chat = Chat(ctx, conversation)
            cursor = await _cursor(session, chat)
            revision = conversation.summary_revision
            rows = await session.scalars(
                history_query(chat, newest=False)
                .where(ChatMessage.position > cursor, ChatMessage.position <= through)
                .limit(16)
            )
            blocks = history_blocks([], conversation.summary, 1)
            last_id = None
            available = settings.token_budget.documents + settings.token_budget.history
            used = sum(estimate_tokens(block) for block in blocks)
            for row in rows:
                block = history_blocks([_message(row)], None, 1)[0]
                used += estimate_tokens(block)
                if used > available:
                    break
                blocks.append(block)
                last_id = row.id
        if last_id is None:
            return

        prompt = load_prompt("summary-v1")
        result = await llm.generate(
            ctx.workspace_id,
            "summary",
            [Message("system", prompt.text), Message("user", "\n".join(blocks))],
            GenerationOptions(
                effort=settings.llm_utility_effort, answer_tokens=500, reasoning_tokens=1000
            ),
            prompt_version=prompt.version,
        )
        if result.stop_reason != StopReason.END:
            return
        # A newer summary or regeneration may have won the race.
        async with sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(
                    Conversation.id == conversation_id,
                    Conversation.workspace_id == ctx.workspace_id,
                    Conversation.summary_revision == revision,
                )
                .values(
                    summary=result.text, summary_message_id=last_id, summary_revision=revision + 1
                )
            )
    except Exception as exc:
        logger.warning("summary_failed", extra={"reason": type(exc).__name__})
