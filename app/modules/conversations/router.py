from collections.abc import AsyncIterator
from datetime import UTC, datetime
from http import HTTPStatus

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.api.docs import STREAM, errors
from app.api.limits import ask_slot
from app.api.pagination import Page, PageParams, paginate
from app.api.streaming import EventStream
from app.core.exceptions import AppError
from app.db.session import Session
from app.modules.audit.service import record
from app.modules.auth.dependencies import CurrentUser
from app.modules.conversations.models import Conversation, Feedback
from app.modules.conversations.repository import (
    ChatNotFoundError,
    OwnedAnswer,
    OwnedChat,
    list_messages,
)
from app.modules.conversations.schemas import (
    ChatAnswer,
    ConversationResponse,
    CreateConversation,
    MessageResponse,
    Rating,
    Rename,
    Review,
)
from app.modules.conversations.service import Service
from app.modules.search.schemas import AskRequest
from app.modules.workspaces.dependencies import ViewerContext
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.rag.citations import check_citations

router = APIRouter(tags=["Conversations"])


async def _limit_chat(request: Request, chat: OwnedChat, user: CurrentUser) -> AsyncIterator[None]:
    async for _ in ask_slot(request, user.id, chat.ctx.workspace_id):
        yield


async def _limit_regeneration(
    request: Request, answer: OwnedAnswer, user: CurrentUser
) -> AsyncIterator[None]:
    async for _ in ask_slot(request, user.id, answer[0].ctx.workspace_id):
        yield


@router.post(
    "/workspaces/{workspace_id}/conversations",
    status_code=HTTPStatus.CREATED,
    responses=errors(WorkspaceNotFoundError),
)
async def create_conversation(
    ctx: ViewerContext,
    user: CurrentUser,
    session: Session,
    body: CreateConversation | None = None,
) -> ConversationResponse:
    """Создаёт личный диалог в пространстве. Название можно задать позже.

    Пример — `{"title":"Доступ"}`
    """
    conversation = Conversation(
        workspace_id=ctx.workspace_id, user_id=user.id, title=(body or CreateConversation()).title
    )
    session.add(conversation)
    await session.commit()
    return ConversationResponse.model_validate(conversation)


@router.get("/workspaces/{workspace_id}/conversations", responses=errors(WorkspaceNotFoundError))
async def conversations(
    ctx: ViewerContext,
    user: CurrentUser,
    session: Session,
    params: PageParams,
) -> Page[ConversationResponse]:
    """Показывает личные диалоги от новых к старым.

    Пример — `GET /api/v1/workspaces/{workspace_id}/conversations?page=1`
    """
    query = (
        select(
            Conversation.id, Conversation.workspace_id, Conversation.title, Conversation.created_at
        )
        .where(Conversation.workspace_id == ctx.workspace_id, Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc(), Conversation.id)
    )
    return await paginate(session, query, params, ConversationResponse)


@router.patch("/conversations/{conversation_id}", responses=errors(ChatNotFoundError))
async def rename(chat: OwnedChat, body: Rename, session: Session) -> ConversationResponse:
    """Меняет заголовок собственного диалога.

    Пример — `{"title":"Авторизация"}`
    """
    chat.conversation.title = body.title
    await session.commit()
    return ConversationResponse.model_validate(chat.conversation)


@router.delete(
    "/conversations/{conversation_id}",
    status_code=HTTPStatus.NO_CONTENT,
    responses=errors(ChatNotFoundError),
)
async def delete_conversation(chat: OwnedChat, session: Session) -> None:
    """Удаляет собственный диалог вместе с сообщениями.

    Пример — `DELETE /api/v1/conversations/{conversation_id}`
    """
    await record(
        session,
        "conversation.delete",
        actor_id=chat.conversation.user_id,
        workspace_id=chat.conversation.workspace_id,
        object_id=chat.conversation.id,
    )
    await session.delete(chat.conversation)
    await session.commit()


@router.get("/conversations/{conversation_id}/messages", responses=errors(ChatNotFoundError))
async def messages(chat: OwnedChat, session: Session, params: PageParams) -> Page[MessageResponse]:
    """Показывает сообщения диалога с вариантами ответов и сохранёнными цитатами.

    Пример — `GET /api/v1/conversations/{conversation_id}/messages?page=1`
    """
    return await list_messages(session, chat, params)


@router.post(
    "/conversations/{conversation_id}/messages",
    dependencies=[Depends(_limit_chat)],
    responses=errors(402, ChatNotFoundError, 409, 502, 503, 504),
)
async def send_message(chat: OwnedChat, body: AskRequest, service: Service) -> ChatAnswer:
    """Сохраняет вопрос и ответ с учётом истории диалога.

    Пример — `{"question":"А как его обновить?"}`
    """
    turn = await service.start(chat, body)
    return await turn.run()


@router.post(
    "/conversations/{conversation_id}/messages/stream",
    status_code=200,
    response_class=Response,
    dependencies=[Depends(_limit_chat)],
    responses={**STREAM, **errors(ChatNotFoundError)},
)
async def stream_message(chat: OwnedChat, body: AskRequest, service: Service) -> EventStream:
    """Сохраняет ответ в диалоге и передаёт его по SSE. При обрыве связи сохраняет полученную
    часть со статусом cancelled.

    Пример — `{"question":"А как его обновить?"}`
    """
    turn = await service.start(chat, body)
    return EventStream(turn.run, turn.message_id, turn.cancel)


@router.post(
    "/messages/{message_id}/regenerate",
    dependencies=[Depends(_limit_regeneration)],
    responses=errors(402, ChatNotFoundError, 409, 502, 503, 504),
)
async def regenerate(answer: OwnedAnswer, service: Service) -> ChatAnswer:
    """Создаёт новый вариант ответа на исходный вопрос без использования кеша ответа.

    Пример — `POST /api/v1/messages/{message_id}/regenerate`
    """
    turn = await service.start(*answer)
    return await turn.run()


@router.post("/messages/{message_id}/review", responses=errors(400, ChatNotFoundError))
async def review(answer: OwnedAnswer, body: Review, session: Session) -> Review:
    """Автор чата подтверждает ответ (`{}`) или исправляет его для следующих вопросов.
    Исходный ответ и снимки цитат сохраняются.

    Пример — `{"correction":"Срок действия — 15 минут [1]."}`
    """
    chat, message = answer
    if message.status not in {"answered", "incomplete", "insufficient_context"}:
        raise AppError("Only completed answers can be reviewed")
    if body.correction is not None:
        await session.refresh(message, ["sources"])
        checked = check_citations(body.correction, {s.source_id for s in message.sources})
        if not body.correction.strip() or checked.invalid:
            raise AppError("Use a nonempty correction and only existing source IDs")
    await session.refresh(chat.conversation, with_for_update=True)
    message.reviewed_content = body.correction
    message.reviewed_at = datetime.now(UTC)
    chat.conversation.summary = chat.conversation.summary_message_id = None
    chat.conversation.summary_revision += 1
    await session.commit()
    return body


@router.post("/messages/{message_id}/feedback", responses=errors(ChatNotFoundError))
async def feedback(answer: OwnedAnswer, body: Rating, session: Session) -> Rating:
    """Записывает или заменяет оценку ответа в своём диалоге. Допустимы 1 и -1.

    Пример — `{"rating":1,"comment":"Помогло"}`
    """
    _, message = answer
    values = body.model_dump()
    statement = insert(Feedback).values(message_id=message.id, **values)
    await session.execute(
        statement.on_conflict_do_update(index_elements=[Feedback.message_id], set_=values)
    )
    await session.commit()
    return body
