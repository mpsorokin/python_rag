"""The scheduler only sends messages, so it gets the broker and no other credentials."""

from celery.signals import setup_logging

from app.core.config import get_broker_settings
from app.core.logging import configure_logging
from app.workers.broker import create_celery

app = create_celery(get_broker_settings())


def _configure_logging(**_: object) -> None:
    configure_logging(get_broker_settings().log_level)


setup_logging.connect(_configure_logging)
