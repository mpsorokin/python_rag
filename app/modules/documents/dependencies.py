from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import select

from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.documents.errors import DocumentNotFoundError
from app.modules.documents.models import Document
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.errors import ForbiddenError
from app.modules.workspaces.models import Role, WorkspaceMember
from app.rag.ingestion import IngestionService


def require_document_role(min_role: Role) -> Callable[..., Awaitable[WorkspaceContext]]:
    """Find the workspace of a document and check the membership in one query."""

    async def resolve(document_id: UUID, session: Session, user: CurrentUser) -> WorkspaceContext:
        result = await session.execute(
            select(WorkspaceMember.workspace_id, WorkspaceMember.role)
            .join(Document, Document.workspace_id == WorkspaceMember.workspace_id)
            .where(Document.id == document_id, WorkspaceMember.user_id == user.id)
        )
        membership = result.one_or_none()
        if membership is None:
            raise DocumentNotFoundError
        workspace_id, role = membership
        if not role.allows(min_role):
            raise ForbiddenError
        return WorkspaceContext(workspace_id, role)

    return resolve


async def get_ingestion(request: Request) -> IngestionService:
    service: IngestionService = request.app.state.ingestion
    return service


DocumentViewerContext = Annotated[WorkspaceContext, Depends(require_document_role(Role.VIEWER))]
DocumentAdminContext = Annotated[WorkspaceContext, Depends(require_document_role(Role.ADMIN))]
Ingestion = Annotated[IngestionService, Depends(get_ingestion)]
