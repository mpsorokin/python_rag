import inspect
from typing import get_type_hints

import pytest
from pydantic import ValidationError

from app.modules.workspaces import repository
from app.modules.workspaces.dependencies import WorkspaceContext
from app.modules.workspaces.models import Role
from app.modules.workspaces.schemas import WorkspaceSettings


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        (Role.VIEWER, {Role.VIEWER}),
        (Role.MEMBER, {Role.VIEWER, Role.MEMBER}),
        (Role.ADMIN, {Role.VIEWER, Role.MEMBER, Role.ADMIN}),
        (Role.OWNER, {Role.VIEWER, Role.MEMBER, Role.ADMIN, Role.OWNER}),
    ],
)
def test_role_matrix(role: Role, allowed: set[Role]) -> None:
    assert {minimum for minimum in Role if role.allows(minimum)} == allowed


@pytest.mark.parametrize(
    "values",
    [
        {"chunk_size": 0},
        {"chunk_size": 128, "chunk_overlap": 128},
        {"chunk_overlap": -1},
        {"context_top_k": 21, "retrieval_top_k": 20},
        {"retrieval_top_k": 101},
        {"temperature": 2.1},
        {"search_mode": "unknown"},
        {"reranking_enabled": "false"},
        {"typo": 7},
    ],
)
def test_invalid_workspace_settings(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        WorkspaceSettings.model_validate(values)


def test_workspace_settings_boundaries() -> None:
    settings = WorkspaceSettings(
        chunk_size=1, chunk_overlap=0, context_top_k=20, retrieval_top_k=20
    )
    assert settings.chunk_size == 1
    assert settings.search_mode == "hybrid"


def test_repository_requires_workspace_context() -> None:
    for _, method in inspect.getmembers(repository, inspect.isfunction):
        if method.__module__ == repository.__name__:
            assert get_type_hints(method)["ctx"] is WorkspaceContext
            assert inspect.signature(method).parameters["ctx"].default is inspect.Parameter.empty
