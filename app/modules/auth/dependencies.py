from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import SecretStr

from app.core.security import decode_access_token
from app.db import rls
from app.db.session import Session
from app.modules.auth.models import User
from app.modules.auth.repository import user_for_session
from app.providers.limits import Rule


async def get_jwt_secret(request: Request) -> SecretStr:
    secret: SecretStr = request.app.state.settings.jwt_secret
    return secret


JwtSecret = Annotated[SecretStr, Depends(get_jwt_secret)]
_bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")


async def session_user(
    request: Request,
    session: Session,
    secret: JwtSecret,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is not None:
        claims = decode_access_token(credentials.credentials, secret)
        if claims is not None:
            user = await user_for_session(session, claims)
            if user is not None:
                state = request.app.state
                await state.limiter.check(Rule("user", user.id, state.settings.rate_limit.user))
                return user
    raise HTTPException(
        HTTPStatus.UNAUTHORIZED,
        detail="A valid access token is required",
        headers={"WWW-Authenticate": "Bearer"},
    )


# Keeps the login role of the API, which sees accounts and invitations but no workspace data.
SessionUser = Annotated[User, Depends(session_user)]


async def current_user(request: Request, session: Session, user: SessionUser) -> User:
    workspace = request.path_params.get("workspace_id")
    try:
        scope = str(UUID(str(workspace))) if workspace else ""
    except ValueError:
        raise HTTPException(422, detail="Invalid workspace ID") from None
    if request.app.state.settings.request_rls:
        await rls.authenticate(session, user.id, scope)
    else:
        await rls.set_scope(session, user.id, scope)
    return user


CurrentUser = Annotated[User, Depends(current_user)]
