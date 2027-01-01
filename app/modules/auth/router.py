from http import HTTPStatus

from fastapi import APIRouter, Request, Response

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

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", status_code=HTTPStatus.CREATED, summary="Регистрация")
async def register(body: Registration, session: Session) -> UserResponse:
    return UserResponse.model_validate(await service.register(session, body))


@router.post("/login", summary="Вход по email и паролю")
async def login(
    body: Credentials, request: Request, response: Response, session: Session, secret: JwtSecret
) -> TokenPair:
    response.headers["Cache-Control"] = "no-store"
    return await service.login(session, body, secret, request.app.state.dummy_password_hash)


@router.post("/refresh", summary="Обновление пары токенов")
async def refresh(
    body: RefreshRequest, response: Response, session: Session, secret: JwtSecret
) -> TokenPair:
    response.headers["Cache-Control"] = "no-store"
    return await service.rotate(session, body.refresh_token.get_secret_value(), secret)


@router.post("/logout", status_code=HTTPStatus.NO_CONTENT, summary="Завершение сессии")
async def logout(body: RefreshRequest, session: Session) -> None:
    await service.logout(session, body.refresh_token.get_secret_value())


@router.get("/me", summary="Текущий пользователь")
async def me(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)
