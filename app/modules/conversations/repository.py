"""Look up private chats through both ownership and active workspace membership."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import selectinload

from app.api.pagination import Page, Pagination
from app.core.exceptions import AppError
from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.conversations.models import ChatMessage, Conversation
from app.modules.conversations.schemas import MessageResponse
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Role, WorkspaceMember


class ChatNotFoundError(AppError):
    status_code = 404
    code = "conversation_not_found"

    def __init__(self) -> None:
        super().__init__("Conversation or message not found")


@dataclass(frozen=True)
class Chat:
    ctx: WorkspaceContext
    conversation: Conversation

    def messages(self) -> Select[ChatMessage]:
        return select(ChatMessage).where(
            ChatMessage.workspace_id == self.ctx.workspace_id,
            ChatMessage.conversation_id == self.conversation.id,
        )


def _owned(user_id: UUID) -> Select[Conversation, Role]:
    return (
        select(Conversation, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Conversation.workspace_id)
        .where(Conversation.user_id == user_id, WorkspaceMember.user_id == user_id)
    )


async def get_chat(conversation_id: UUID, session: Session, user: CurrentUser) -> Chat:
    row = (
        await session.execute(_owned(user.id).where(Conversation.id == conversation_id))
    ).one_or_none()
    if not row:
        raise ChatNotFoundError
    conversation, role = row
    return Chat(WorkspaceContext(conversation.workspace_id, role), conversation)


async def get_answer(
    message_id: UUID, session: Session, user: CurrentUser
) -> tuple[Chat, ChatMessage]:
    query = (
        _owned(user.id)
        .add_columns(ChatMessage)
        .join(ChatMessage, ChatMessage.conversation_id == Conversation.id)
        .where(ChatMessage.id == message_id, ChatMessage.role == "assistant")
    )
    row = (await session.execute(query)).one_or_none()
    if not row:
        raise ChatNotFoundError
    conversation, role, message = row
    return Chat(WorkspaceContext(conversation.workspace_id, role), conversation), message


OwnedChat = Annotated[Chat, Depends(get_chat)]
OwnedAnswer = Annotated[tuple[Chat, ChatMessage], Depends(get_answer)]


async def list_messages(session: Session, chat: Chat, params: Pagination) -> Page[MessageResponse]:
    query = chat.messages()
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = await session.scalars(
        query.options(selectinload(ChatMessage.sources), selectinload(ChatMessage.feedback))
        .order_by(ChatMessage.position, ChatMessage.variant)
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
    )
    return Page[MessageResponse](
        items=[MessageResponse.model_validate(row) for row in rows],
        total=total or 0,
        page=params.page,
        page_size=params.page_size,
    )


def history_query(chat: Chat, *, newest: bool) -> Select[ChatMessage]:
    # One successful variant per position. A failed regeneration leaves the old one active.
    order = ChatMessage.position.desc() if newest else ChatMessage.position.asc()
    return (
        chat.messages()
        .where(ChatMessage.status.in_(("sent", "answered", "incomplete", "insufficient_context")))
        .ext(distinct_on(ChatMessage.position))
        .order_by(order, ChatMessage.variant.desc())
    )
