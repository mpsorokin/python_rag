from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select

from app.api.docs import errors
from app.api.limits import AuthLimit, limit_mail
from app.api.pagination import Page, PageParams, paginate
from app.db.session import Session
from app.modules.audit.dependencies import audit_denials
from app.modules.auth.dependencies import CurrentUser, SessionUser
from app.modules.invitations import service
from app.modules.invitations.models import Invitation
from app.modules.workspaces.dependencies import AdminContext, AdminWriteContext
from app.modules.workspaces.errors import AlreadyMemberError, WorkspaceNotFoundError
from app.modules.workspaces.models import Role
from app.modules.workspaces.schemas import MemberCreate
from app.providers.mail import Mail, MailUnavailableError

router = APIRouter(tags=["Invitations"])


class InvitationToken(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    token: SecretStr = Field(min_length=1, max_length=256)


class InvitationResponse(BaseModel):
    """Never contains the token. Only the invited person may receive it."""

    id: UUID
    email: str
    role: Role
    invited_by: UUID | None
    created_at: datetime
    expires_at: datetime


@router.post(
    "/auth/verification",
    status_code=HTTPStatus.ACCEPTED,
    summary="Подтвердить адрес",
    dependencies=[AuthLimit],
    responses=errors(MailUnavailableError),
)
async def verify_address(user: SessionUser, request: Request, session: Session, mail: Mail) -> None:
    """Отправляет одноразовый токен на адрес текущего пользователя.

    Пример — `POST /api/v1/auth/verification`
    """
    await limit_mail(request, user.id)
    _, token = await service.issue(session, user.email, invited_by=user.id)
    await session.commit()
    await service.deliver(mail, user.email, token)


@router.post(
    "/auth/invitations/accept",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Принять приглашение",
    dependencies=[AuthLimit],
    responses=errors(service.InvalidInvitationError),
)
async def accept(
    body: InvitationToken, user: SessionUser, request: Request, session: Session
) -> None:
    """Подтверждает адрес и выдаёт роль из приглашения. Токен действует один раз и только для
    своего адреса. Если пригласивший потерял право выдать эту роль, приглашение недействительно.

    Пример — `{"token":"one-time-token"}`
    """
    await service.accept(
        session,
        user,
        body.token.get_secret_value(),
        row_policies=request.app.state.settings.request_rls,
    )


@router.get(
    "/workspaces/{workspace_id}/invitations",
    summary="Действующие приглашения",
    responses=errors(403, WorkspaceNotFoundError),
)
async def list_invitations(
    ctx: AdminContext, session: Session, params: PageParams
) -> Page[InvitationResponse]:
    """Показывает администратору неиспользованные приглашения без токенов.

    Пример — `GET /api/v1/workspaces/{workspace_id}/invitations`
    """
    query = (
        select(
            Invitation.id,
            Invitation.email,
            Invitation.role,
            Invitation.invited_by,
            Invitation.created_at,
            Invitation.expires_at,
        )
        .where(
            Invitation.workspace_id == ctx.workspace_id,
            Invitation.accepted_at.is_(None),
            Invitation.expires_at > datetime.now(UTC),
        )
        .order_by(Invitation.created_at, Invitation.id)
    )
    return await paginate(session, query, params, InvitationResponse)


@router.post(
    "/workspaces/{workspace_id}/invitations",
    status_code=HTTPStatus.CREATED,
    summary="Пригласить по email",
    dependencies=[audit_denials("invitation.create")],
    responses=errors(403, WorkspaceNotFoundError, AlreadyMemberError, MailUnavailableError),
)
async def invite(
    body: MemberCreate,
    ctx: AdminWriteContext,
    user: CurrentUser,
    request: Request,
    session: Session,
    mail: Mail,
) -> InvitationResponse:
    """Отправляет одноразовый токен на указанный адрес. Новое приглашение заменяет прежнее.
    Только владелец может пригласить владельца.

    Пример — `{"email":"reader@example.com","role":"viewer"}`
    """
    await limit_mail(request, user.id)
    invitation, token = await service.invite(session, user.id, ctx, body.email, body.role)
    await service.deliver(mail, body.email, token)
    return InvitationResponse.model_validate(invitation, from_attributes=True)


@router.delete(
    "/workspaces/{workspace_id}/invitations/{invitation_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Отозвать приглашение",
    dependencies=[audit_denials("invitation.revoke")],
    responses=errors(403, service.InvitationNotFoundError),
)
async def revoke(
    invitation_id: UUID, ctx: AdminWriteContext, user: CurrentUser, session: Session
) -> None:
    """Удаляет неиспользованное приглашение. Его токен сразу перестаёт действовать.

    Пример — `DELETE /api/v1/workspaces/{workspace_id}/invitations/{invitation_id}`
    """
    await service.revoke(session, user.id, ctx, invitation_id)
