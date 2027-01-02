"""Health probes for the orchestrator, outside /api/v1."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from http import HTTPStatus
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.api.docs import errors

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["Infrastructure"])

type HealthCheck = Callable[[], Awaitable[object]]
type CheckStatus = Literal["ok", "error"]


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadinessResponse(BaseModel):
    status: CheckStatus
    checks: dict[str, CheckStatus]


class ReadinessProbe:
    def __init__(self, checks: Mapping[str, HealthCheck], timeout_seconds: float) -> None:
        self._checks = checks
        self._timeout_seconds = timeout_seconds

    async def _run_one(self, name: str, check: HealthCheck) -> CheckStatus:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                await check()
        except Exception as exc:
            # Keep diagnostics in logs because this endpoint is public.
            logger.warning(
                "readiness_check_failed",
                extra={"dependency": name, "error_type": type(exc).__name__},
            )
            return "error"
        return "ok"

    async def run(self) -> ReadinessResponse:
        results = await asyncio.gather(*(self._run_one(n, c) for n, c in self._checks.items()))
        checks = dict(zip(self._checks, results, strict=True))
        status: CheckStatus = "ok" if all(r == "ok" for r in results) else "error"
        return ReadinessResponse(status=status, checks=checks)


def get_readiness_probe(request: Request) -> ReadinessProbe:
    probe = request.app.state.readiness_probe
    assert isinstance(probe, ReadinessProbe)  # noqa: S101 - initialized during lifespan
    return probe


@router.get(
    "/live",
    summary="Процесс работает",
    responses={
        **errors(500),
        200: {"content": {"application/json": {"example": {"status": "ok"}}}},
    },
)
async def live() -> LivenessResponse:
    """Проверяет только процесс API без обращений к зависимостям."""
    return LivenessResponse()


@router.get(
    "/ready",
    summary="Зависимости доступны",
    responses={
        **errors(500),
        HTTPStatus.SERVICE_UNAVAILABLE: {"model": ReadinessResponse},
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "status": "ok",
                        "checks": {"postgres": "ok", "redis": "ok", "s3": "ok"},
                    }
                }
            }
        },
    },
)
async def ready(
    response: Response, probe: Annotated[ReadinessProbe, Depends(get_readiness_probe)]
) -> ReadinessResponse:
    """Проверяет PostgreSQL, Redis и S3 параллельно. При любом сбое возвращает 503 и результаты
    проверок."""
    result = await probe.run()
    if result.status != "ok":
        response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
    return result
