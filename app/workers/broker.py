"""Celery configuration shared by the API producer, worker and beat."""

import asyncio
import logging
from urllib.parse import quote
from uuid import UUID

from celery import Celery

from app.core.config import BrokerSettings

logger = logging.getLogger(__name__)

INGEST = "knowledgehub.ingest"
OCR = "knowledgehub.ocr"
EVALUATE = "knowledgehub.evaluate"
RECOVER = "knowledgehub.recover"
CLEANUP = "knowledgehub.cleanup"


def create_celery(settings: BrokerSettings) -> Celery:
    password = quote(settings.redis_password.get_secret_value(), safe="")
    url = f"redis://:{password}@{settings.redis_host}:{settings.redis_port}/{settings.redis_broker_db}"
    app = Celery("knowledgehub", broker=url)
    app.conf.update(
        task_ignore_result=True,
        task_routes={OCR: {"queue": "ocr"}},
        task_serializer="json",
        accept_content=["json"],
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_soft_time_limit=840,
        task_time_limit=900,
        broker_transport_options={"visibility_timeout": 1800, "socket_connect_timeout": 2},
        beat_schedule={
            "recover-ingestion": {"task": RECOVER, "schedule": 10, "options": {"expires": 10}},
            "cleanup": {"task": CLEANUP, "schedule": 3600},
        },
    )
    return app


async def send_job(app: Celery, job_id: UUID, *, task: str = INGEST) -> None:
    try:
        # Kombu is synchronous. The durable pending row covers a failed publish.
        await asyncio.to_thread(app.send_task, task, args=[str(job_id)], retry=False)
    except Exception:
        logger.warning("job_dispatch_failed", extra={"job_id": job_id, "task": task})
