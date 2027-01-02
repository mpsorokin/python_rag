"""Prometheus endpoint. Keep it out of the public routes of a reverse proxy."""

import logging
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.api.docs import errors
from app.core.metrics import INGESTION_JOBS, INGESTION_OLDEST_SECONDS
from app.modules.documents.models import FINAL_STATUSES, IngestionJob, JobStatus

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Infrastructure"])


@router.get(
    "/metrics",
    summary="Метрики Prometheus",
    response_class=Response,
    responses={
        **errors(404, 500),
        200: {
            "content": {
                "text/plain": {"schema": {"type": "string"}, "example": "process_open_fds 42\n"}
            }
        },
    },
)
async def metrics(request: Request) -> Response:
    """Передайте отдельный токен мониторинга в заголовке `Authorization: Bearer <METRICS_TOKEN>`.
    При пустом или неверном токене сервер возвращает 404."""
    token = request.app.state.settings.metrics_token.get_secret_value()
    expected = f"Bearer {token}".encode()
    provided = request.headers.get("Authorization", "").encode()
    if not token or not secrets.compare_digest(provided, expected):
        raise HTTPException(404)
    try:
        await _observe_jobs(request)
    except (SQLAlchemyError, OSError):
        # Metrics matter most during an outage.
        logger.warning("job_metrics_unavailable")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


async def _observe_jobs(request: Request) -> None:
    async with request.app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(IngestionJob.status, func.count(), func.min(IngestionJob.created_at))
                .where(IngestionJob.status.not_in(FINAL_STATUSES))
                .group_by(IngestionJob.status)
            )
        ).all()
    counts = {status: count for status, count, _ in rows}
    for status in JobStatus:
        if status not in FINAL_STATUSES:
            INGESTION_JOBS.labels(status.value).set(counts.get(status, 0))
    oldest = min((created for _, _, created in rows), default=None)
    age = (datetime.now(UTC) - oldest).total_seconds() if oldest else 0
    INGESTION_OLDEST_SECONDS.set(age)
