"""Background Celery tasks for worker health checks and document ingestion."""

from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from app.database import SessionLocal
from app.repositories.operations import AuditLogRepository, IngestionJobRepository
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


@celery_app.task(name="app.workers.tasks.scan_and_extract_source")
def scan_and_extract_source(source_id: str, job_id: str) -> dict[str, Any]:
    """Scan an authorized folder and run document extraction in the Celery worker."""
    db = SessionLocal()
    try:
        return run_source_scan_and_extraction(
            db,
            source_id=uuid.UUID(source_id),
            job_id=uuid.UUID(job_id),
        )
    finally:
        db.close()
