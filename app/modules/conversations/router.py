from collections.abc import AsyncIterator
from http import HTTPStatus

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.api.limits import ask_slot
from app.api.pagination import Page, PageParams, paginate
from app.api.streaming import EventStream
from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.conversations.models import Conversation, Feedback
from app.modules.conversations.repository import OwnedAnswer, OwnedChat, list_messages
from app.modules.conversations.schemas import (
    ChatAnswer,
    ConversationResponse,
    CreateConversation,
    MessageResponse,
    Rating,
    Rename,
)
from app.modules.conversations.service import Service
from app.modules.search.schemas import AskRequest
from app.modules.workspaces.dependencies import ViewerContext

router = APIRouter(tags=["Conversations"])


async def _limit_chat(request: Request, chat: OwnedChat, user: CurrentUser) -> AsyncIterator[None]:
    async for _ in ask_slot(request, user.id, chat.ctx.workspace_id):
        yield


async def _limit_regeneration(
    request: Request, answer: OwnedAnswer, user: CurrentUser
) -> AsyncIterator[None]:
    async for _ in ask_slot(request, user.id, answer[0].ctx.workspace_id):
        yield


@router.post("/workspaces/{workspace_id}/conversations", status_code=HTTPStatus.CREATED)
async def create_conversation(
    ctx: ViewerContext,
    user: CurrentUser,
    session: Session,
    body: CreateConversation | None = None,
) -> ConversationResponse:
    conversation = Conversation(
        workspace_id=ctx.workspace_id, user_id=user.id, title=(body or CreateConversation()).title
    )
    session.add(conversation)
    await session.commit()
    return ConversationResponse.model_validate(conversation)


@router.get("/workspaces/{workspace_id}/conversations")
async def conversations(
    ctx: ViewerContext,
    user: CurrentUser,
    session: Session,
    params: PageParams,
) -> Page[ConversationResponse]:
    query = (
        select(
            Conversation.id, Conversation.workspace_id, Conversation.title, Conversation.created_at
        )
        .where(Conversation.workspace_id == ctx.workspace_id, Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc(), Conversation.id)
    )
    return await paginate(session, query, params, ConversationResponse)


@router.patch("/conversations/{conversation_id}")
async def rename(chat: OwnedChat, body: Rename, session: Session) -> ConversationResponse:
    chat.conversation.title = body.title
    await session.commit()
    return ConversationResponse.model_validate(chat.conversation)


@router.delete("/conversations/{conversation_id}", status_code=HTTPStatus.NO_CONTENT)
async def delete_conversation(chat: OwnedChat, session: Session) -> None:
    await session.delete(chat.conversation)
    await session.commit()


@router.get("/conversations/{conversation_id}/messages")
async def messages(chat: OwnedChat, session: Session, params: PageParams) -> Page[MessageResponse]:
    return await list_messages(session, chat, params)


@router.post("/conversations/{conversation_id}/messages", dependencies=[Depends(_limit_chat)])
async def send_message(chat: OwnedChat, body: AskRequest, service: Service) -> ChatAnswer:
    turn = await service.start(chat, body)
    return await turn.run()


@router.post(
    "/conversations/{conversation_id}/messages/stream",
    status_code=200,
    response_class=EventStream,
    dependencies=[Depends(_limit_chat)],
)
async def stream_message(chat: OwnedChat, body: AskRequest, service: Service) -> EventStream:
    turn = await service.start(chat, body)
    return EventStream(turn.run, turn.message_id, turn.cancel)


@router.post("/messages/{message_id}/regenerate", dependencies=[Depends(_limit_regeneration)])
async def regenerate(answer: OwnedAnswer, service: Service) -> ChatAnswer:
    turn = await service.start(*answer)
    return await turn.run()


@router.post("/messages/{message_id}/feedback")
async def feedback(answer: OwnedAnswer, body: Rating, session: Session) -> Rating:
    _, message = answer
    values = body.model_dump()
    statement = insert(Feedback).values(message_id=message.id, **values)
    await session.execute(
        statement.on_conflict_do_update(index_elements=[Feedback.message_id], set_=values)
    )
    await session.commit()
    return body
