from http import HTTPStatus

from fastapi import APIRouter, Request, Response

from app.api.docs import errors
from app.api.limits import AuthLimit, limit_login
from app.db.session import Session
from app.modules.auth import service
from app.modules.auth.dependencies import CurrentUser, JwtSecret
from app.modules.auth.schemas import (
    Credentials,
    RefreshRequest,
    Registration,
    TokenPair,
    UserResponse,
)
from app.modules.invitations.service import InvalidInvitationError

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    status_code=HTTPStatus.CREATED,
    summary="Регистрация",
    dependencies=[AuthLimit],
    responses=errors(
        service.InvitationRequiredError, service.EmailInUseError, InvalidInvitationError
    ),
)
async def register(body: Registration, request: Request, session: Session) -> UserResponse:
    """Создаёт учётную запись с уникальным email. Пароль от 8 до 256 символов.

    Токен `invitation` подтверждает адрес и сразу даёт роль, если приглашение из пространства.
    Он же возвращает владельцу адреса неподтверждённую учётную запись: меняет её пароль и
    завершает прежние сессии.

    Пример — `{"email":"reader@example.com","password":"example-pass"}`
    """
    return UserResponse.model_validate(
        await service.register(session, body, request.app.state.settings)
    )


@router.post(
    "/login",
    summary="Вход по email и паролю",
    dependencies=[AuthLimit],
    responses=errors(service.InvalidCredentialsError),
)
async def login(
    body: Credentials, request: Request, response: Response, session: Session, secret: JwtSecret
) -> TokenPair:
    """Выдаёт пару access и refresh токенов. Для запросов используйте Bearer access token.

    Пример — `{"email":"reader@example.com","password":"example-pass"}`
    """
    response.headers["Cache-Control"] = "no-store"
    await limit_login(request, body.email)
    return await service.login(session, body, secret, request.app.state.dummy_password_hash)


@router.post(
    "/refresh",
    summary="Обновление пары токенов",
    dependencies=[AuthLimit],
    responses=errors(service.InvalidRefreshError),
)
async def refresh(
    body: RefreshRequest, response: Response, session: Session, secret: JwtSecret
) -> TokenPair:
    """Заменяет оба токена. Повторное использование старого refresh токена отзывает всю сессию.

    Пример — `{"refresh_token":"previous-token"}`
    """
    response.headers["Cache-Control"] = "no-store"
    return await service.rotate(session, body.refresh_token.get_secret_value(), secret)


@router.post("/logout", status_code=HTTPStatus.NO_CONTENT, summary="Завершение сессии")
async def logout(body: RefreshRequest, session: Session) -> None:
    """Отзывает сессию целиком. Повторный запрос также возвращает 204.

    Пример — `{"refresh_token":"current-token"}`
    """
    await service.logout(session, body.refresh_token.get_secret_value())


@router.get("/me", summary="Текущий пользователь", responses=errors(401))
async def me(user: CurrentUser) -> UserResponse:
    """Возвращает профиль владельца текущей сессии.

    Пример — `GET /api/v1/auth/me`
    """
    return UserResponse.model_validate(user)
