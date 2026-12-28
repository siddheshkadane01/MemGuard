"""Celery application configured for tenant-scoped maintenance tasks."""

from celery import Celery  # type: ignore[import-untyped]

from memguard.core.config import get_settings

settings = get_settings()
broker_url = settings.redis_url or "redis://localhost:6379/0"
celery_app = Celery("memguard", broker=broker_url, backend=broker_url)
celery_app.conf.update(
    task_track_started=True,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
)
celery_app.autodiscover_tasks(["memguard.consolidation"])
