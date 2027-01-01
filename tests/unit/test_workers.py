from unittest.mock import Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.providers.cache.keys import retrieval
from app.workers.broker import INGEST, create_celery, send_job


def test_celery_delivery_bounds(fake_settings: Settings) -> None:
    with create_celery(fake_settings) as app:
        config = app.conf
        assert config.task_acks_late and config.task_reject_on_worker_lost
        assert config.worker_prefetch_multiplier == 1
        assert config.task_soft_time_limit < config.task_time_limit
        assert config.broker_transport_options["visibility_timeout"] > config.task_time_limit
        assert config.broker_url.endswith(f"/{fake_settings.redis_broker_db}")
    with pytest.raises(ValidationError, match="separate databases"):
        Settings.model_validate(
            {**fake_settings.model_dump(), "redis_cache_db": fake_settings.redis_broker_db}
        )


async def test_dispatch_failure_leaves_recovery_to_the_scanner() -> None:
    app = Mock()
    app.send_task.side_effect = ConnectionError
    job_id = uuid4()
    await send_job(app, job_id)
    app.send_task.assert_called_once_with(INGEST, args=[str(job_id)], retry=False)


def test_retrieval_key_has_stable_nested_options_and_scoping() -> None:
    workspace = uuid4()
    options = {"k": 3, "filters": {"page": 2, "filename": "guide.md"}}
    key = retrieval(workspace, 1, "model", options, "question")
    assert "question" not in key and "guide.md" not in key
    assert key == retrieval(
        workspace, 1, "model", {"filters": {"filename": "guide.md", "page": 2}, "k": 3}, "question"
    )
    assert key != retrieval(workspace, 2, "model", options, "question")
    assert key != retrieval(workspace, 1, "other", options, "question")
    assert key != retrieval(uuid4(), 1, "model", options, "question")
    assert key != retrieval(workspace, 1, "model", {**options, "k": 5}, "question")
