from http import HTTPStatus

from app.core.exceptions import AppError


class WorkspaceNotFoundError(AppError):
    status_code = HTTPStatus.NOT_FOUND
    code = "workspace_not_found"

    def __init__(self) -> None:
        super().__init__("Workspace not found")


class ForbiddenError(AppError):
    status_code = HTTPStatus.FORBIDDEN
    code = "insufficient_role"

    def __init__(self) -> None:
        super().__init__("Insufficient permissions")


class MemberNotFoundError(AppError):
    status_code = HTTPStatus.NOT_FOUND
    code = "member_not_found"


class AlreadyMemberError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "already_member"


class LastOwnerError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "last_owner"
