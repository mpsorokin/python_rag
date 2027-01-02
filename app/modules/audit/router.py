from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.api.docs import errors
from app.api.pagination import Page, PageParams, paginate
from app.db.session import Session
from app.modules.audit.models import AuditEvent
from app.modules.workspaces.dependencies import OwnerContext
from app.modules.workspaces.errors import WorkspaceNotFoundError

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Audit"])


class AuditEventResponse(BaseModel):
    id: UUID
    created_at: datetime
    actor_id: UUID | None
    action: str
    object_id: UUID | None
    result: Literal["success", "denied"]
    request_id: str | None
    details: dict[str, Any]


@router.get("/audit", summary="Журнал изменений", responses=errors(403, WorkspaceNotFoundError))
async def list_events(
    ctx: OwnerContext, session: Session, params: PageParams, request_id: str | None = None
) -> Page[AuditEventResponse]:
    """Показывает владельцу изменения доступа, лимитов и удаления от новых к старым.

    `actor_id` пуст у действий оператора. Пример —
    `GET /api/v1/workspaces/{workspace_id}/audit?request_id=req_abc123`
    """
    query = (
        select(
            AuditEvent.id,
            AuditEvent.created_at,
            AuditEvent.actor_id,
            AuditEvent.action,
            AuditEvent.object_id,
            AuditEvent.result,
            AuditEvent.request_id,
            AuditEvent.details,
        )
        .where(AuditEvent.workspace_id == ctx.workspace_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
    )
    if request_id:
        query = query.where(AuditEvent.request_id == request_id)
    return await paginate(session, query, params, AuditEventResponse)
