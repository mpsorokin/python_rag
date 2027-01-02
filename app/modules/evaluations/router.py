from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.docs import errors
from app.api.limits import AskLimit
from app.db.session import Session
from app.modules.auth.dependencies import CurrentUser
from app.modules.evaluations.config import Experiment
from app.modules.evaluations.models import EvaluationResult, EvaluationRun
from app.modules.evaluations.runner import enqueue
from app.modules.workspaces.dependencies import AdminContext
from app.modules.workspaces.errors import WorkspaceNotFoundError
from app.modules.workspaces.models import WorkspaceMember

router = APIRouter(tags=["Evaluations"])


class RunInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    workspace_id: UUID
    status: str
    error: str | None
    configuration: dict[str, Any]
    dataset_version: str
    commit: str
    spent_usd: Decimal
    reserved_usd: Decimal
    created_at: datetime


class Result(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    variant: str
    repetition: int
    question_id: str
    category: str
    metrics: dict[str, float | None]
    details: dict[str, Any]


class Report(RunInfo):
    results: list[Result]


async def report(session: AsyncSession, run: EvaluationRun) -> Report:
    results = await session.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.run_id == run.id)
        .order_by(
            EvaluationResult.variant, EvaluationResult.repetition, EvaluationResult.question_id
        )
    )
    return Report(
        **RunInfo.model_validate(run).model_dump(),
        results=[Result.model_validate(r) for r in results],
    )


@router.post(
    "/workspaces/{workspace_id}/evaluations",
    status_code=202,
    dependencies=[AskLimit],
    responses=errors(400, 402, 403, WorkspaceNotFoundError),
)
async def start(body: Experiment, ctx: AdminContext, session: Session, request: Request) -> RunInfo:
    """Администратор запускает эксперимент в фоне. Все наборы кроме keyword могут расходовать
    средства.

    Пример — `{"suite":"keyword","budget_usd":"0.01"}`
    """
    run = await enqueue(session, ctx.workspace_id, body, request.app.state.settings)
    await request.app.state.dispatch_evaluation(run.id)
    return RunInfo.model_validate(run)


@router.get("/evaluations/{run_id}", responses=errors(WorkspaceNotFoundError))
async def get_report(run_id: UUID, user: CurrentUser, session: Session) -> Report:
    """Показывает участнику состояние эксперимента, затраты и результаты по вопросам.

    Пример — `GET /api/v1/evaluations/{run_id}`
    """
    run = await session.scalar(
        select(EvaluationRun)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == EvaluationRun.workspace_id)
        .where(EvaluationRun.id == run_id, WorkspaceMember.user_id == user.id)
    )
    if run is None:
        raise WorkspaceNotFoundError
    return await report(session, run)
