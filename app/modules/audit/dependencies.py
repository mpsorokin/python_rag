from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from fastapi import Depends, Request

from app.db.session import Session
from app.modules.audit.service import record
from app.modules.auth.dependencies import CurrentUser
from app.modules.workspaces.errors import ForbiddenError, LastOwnerError


def audit_denials(action: str) -> Any:
    """Record refusals to members. Outsiders get 404 and cannot fill a foreign log."""

    async def watch(
        workspace_id: UUID, request: Request, session: Session, user: CurrentUser
    ) -> AsyncIterator[None]:
        actor_id = user.id
        try:
            yield
        except (ForbiddenError, LastOwnerError) as exc:
            # Nothing of the refused change may be committed together with the event.
            await session.rollback()
            target = request.path_params.get("user_id")
            await record(
                session,
                action,
                actor_id=actor_id,
                workspace_id=workspace_id,
                object_id=UUID(str(target)) if target else workspace_id,
                result="denied",
                reason=exc.code,
            )
            await session.commit()
            raise

    return Depends(watch)
