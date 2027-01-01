from http import HTTPStatus
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import SecretStr

from app.core.security import decode_access_token
from app.db.session import Session
from app.modules.auth.models import User
from app.modules.auth.repository import user_for_session


async def get_jwt_secret(request: Request) -> SecretStr:
    secret: SecretStr = request.app.state.settings.jwt_secret
    return secret


JwtSecret = Annotated[SecretStr, Depends(get_jwt_secret)]
_bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")


async def current_user(
    session: Session,
    secret: JwtSecret,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is not None:
        claims = decode_access_token(credentials.credentials, secret)
        if claims is not None:
            user = await user_for_session(session, claims)
            if user is not None:
                return user
    raise HTTPException(
        HTTPStatus.UNAUTHORIZED,
        detail="Требуется действующий access-токен",
        headers={"WWW-Authenticate": "Bearer"},
    )


CurrentUser = Annotated[User, Depends(current_user)]
