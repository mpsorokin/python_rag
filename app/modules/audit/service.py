"""Append-only record of changes to access, limits and data."""

from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_var
from app.modules.audit.models import AuditEvent


async def record(
    session: AsyncSession,
    action: str,
    *,
    actor_id: UUID | None,
    workspace_id: UUID | None = None,
    object_id: UUID | None = None,
    result: Literal["success", "denied"] = "success",
    **details: Any,
) -> None:
    """Call it in the transaction of the change, while the actor is still a member.

    Details may hold roles and settings. Never pass addresses, tokens or text.
    """
    await session.execute(
        insert(AuditEvent).values(
            id=uuid4(),
            actor_id=actor_id,
            workspace_id=workspace_id,
            action=action,
            object_id=object_id,
            result=result,
            request_id=request_id_var.get(),
            details=details,
        )
    )
