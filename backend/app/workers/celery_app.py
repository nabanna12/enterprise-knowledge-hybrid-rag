"""Celery application configuration for Redis broker and Windows solo-pool execution."""

from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "enterprise_knowledge_ai",
    broker=settings.effective_celery_broker_url,
    backend=settings.effective_celery_result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    task_track_started=True,
    result_expires=3600,
    # Windows compatibility: use --pool=solo when starting the worker CLI.
    worker_hijack_root_logger=False,
)
