"""Celery application instance.

Tasks are auto-discovered from `apps.scraper.tasks` once that module lands in step 2.
"""

from __future__ import annotations

from celery import Celery

from apps.config import get_settings
from apps.logging_setup import configure_logging

configure_logging()
settings = get_settings()

celery_app = Celery(
    "appscope",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_max_tasks_per_child=200,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
)

# Will be populated in step 2.
celery_app.autodiscover_tasks(["apps.scraper"])
