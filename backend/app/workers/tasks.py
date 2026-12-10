"""Background Celery tasks for worker health checks and document ingestion."""

from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from app.core.exceptions import AppError
from app.database import SessionLocal
from app.repositories.operations import AuditLogRepository, IngestionJobRepository
from app.services.orchestration.ingestion import (
    reconcile_all_sources,
    remove_authorized_file,
    sync_authorized_file,
)
from app.services.orchestration.ingestion_phase3 import run_source_scan_and_extraction
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.workers.tasks.ping_worker")
def ping_worker(job_id: str, message: str = "ping") -> dict[str, str]:
    """Verify Redis -> Celery -> PostgreSQL roundtrip by updating an IngestionJob row."""
    parsed_id = uuid.UUID(job_id)
    db = SessionLocal()
    try:
        job_repo = IngestionJobRepository(db)
        audit_repo = AuditLogRepository(db)

        job_repo.mark_running(parsed_id)
        summary = {
            "message": message,
            "worker_timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "pong",
        }
        job_repo.mark_completed(parsed_id, result_summary=summary)
        audit_repo.record(
            action="worker.ping_completed",
            resource_type="ingestion_job",
            resource_id=job_id,
            details={"message": message},
        )
        return summary
    except Exception as exc:
        logger.exception("ping_worker task failed for job_id=%s", job_id)
        IngestionJobRepository(db).mark_failed(parsed_id, str(exc))
        raise
    finally:
        db.close()


@celery_app.task(
    name="app.workers.tasks.scan_and_extract_source",
    autoretry_for=(Exception,),
    dont_autoretry_for=(AppError,),
    max_retries=3,
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
)
def scan_and_extract_source(
    source_id: str,
    job_id: str,
    force_reindex: bool = False,
) -> dict[str, Any]:
    """Scan an authorized folder and run extraction, chunking, and embedding in Celery."""
    db = SessionLocal()
    try:
        return run_source_scan_and_extraction(
            db,
            source_id=uuid.UUID(source_id),
            job_id=uuid.UUID(job_id),
            force_reindex=force_reindex,
        )
    finally:
        db.close()


@celery_app.task(
    name="app.workers.tasks.sync_authorized_file",
    autoretry_for=(Exception,),
    dont_autoretry_for=(AppError,),
    max_retries=3,
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
)
def sync_authorized_file_task(
    source_id: str,
    file_path: str,
    force_reindex: bool = False,
) -> dict[str, Any]:
    """Incrementally extract, chunk, and embed a single modified/created file."""
    db = SessionLocal()
    try:
        return sync_authorized_file(
            db,
            uuid.UUID(source_id),
            file_path,
            force_reindex=force_reindex,
        )
    finally:
        db.close()


@celery_app.task(
    name="app.workers.tasks.remove_authorized_file",
    autoretry_for=(Exception,),
    dont_autoretry_for=(AppError,),
    max_retries=3,
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
)
def remove_authorized_file_task(source_id: str, file_path: str) -> dict[str, Any]:
    """Remove a deleted authorized file and cascade-clean chunks/embeddings."""
    db = SessionLocal()
    try:
        return remove_authorized_file(db, uuid.UUID(source_id), file_path)
    finally:
        db.close()


@celery_app.task(
    name="app.workers.tasks.reconcile_sources",
    autoretry_for=(Exception,),
    dont_autoretry_for=(AppError,),
    max_retries=3,
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
)
def reconcile_sources_task(job_id: str | None = None) -> dict[str, Any]:
    """Reconcile all enabled auto-sync sources via SHA-256 hash and deletion checks."""
    db = SessionLocal()
    parsed_job_id = uuid.UUID(job_id) if job_id else None
    try:
        if parsed_job_id is not None:
            IngestionJobRepository(db).mark_running(parsed_job_id)
        summary = reconcile_all_sources(db)
        if parsed_job_id is not None:
            IngestionJobRepository(db).mark_completed(parsed_job_id, result_summary=summary)
        return summary
    except Exception as exc:
        if parsed_job_id is not None:
            IngestionJobRepository(db).mark_failed(parsed_job_id, str(exc))
        raise
    finally:
        db.close()
