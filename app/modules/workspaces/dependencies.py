from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import select

from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.workspaces.errors import ForbiddenError, WorkspaceNotFoundError
from app.modules.workspaces.models import Role, Workspace, WorkspaceMember


@dataclass(frozen=True)
class WorkspaceContext:
    workspace_id: UUID
    role: Role


def require_role(
    min_role: Role, *, lock_workspace: bool = False
) -> Callable[..., Awaitable[WorkspaceContext]]:
    async def resolve(workspace_id: UUID, session: Session, user: CurrentUser) -> WorkspaceContext:
        membership = select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
        if lock_workspace:
            # Serialize changes to a workspace, including concurrent owner demotions.
            # Recheck the actor's current role after acquiring the lock.
            locked = await session.scalar(
                select(Workspace.id)
                .where(Workspace.id == workspace_id, membership.exists())
                .with_for_update()
            )
            if locked is None:
                raise WorkspaceNotFoundError
        role = await session.scalar(membership)
        if role is None:
            raise WorkspaceNotFoundError
        if not role.allows(min_role):
            raise ForbiddenError
        return WorkspaceContext(workspace_id, role)

    return resolve


ViewerContext = Annotated[WorkspaceContext, Depends(require_role(Role.VIEWER))]
MemberContext = Annotated[WorkspaceContext, Depends(require_role(Role.MEMBER))]
AdminContext = Annotated[WorkspaceContext, Depends(require_role(Role.ADMIN))]
OwnerContext = Annotated[WorkspaceContext, Depends(require_role(Role.OWNER))]
AdminWriteContext = Annotated[
    WorkspaceContext, Depends(require_role(Role.ADMIN, lock_workspace=True))
]
OwnerWriteContext = Annotated[
    WorkspaceContext, Depends(require_role(Role.OWNER, lock_workspace=True))
]
