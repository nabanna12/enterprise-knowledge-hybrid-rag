"""Authenticated system and Celery worker verification endpoints."""

import uuid

from fastapi import APIRouter, status

from app.api.dependencies import DbSession, LocalAuthToken
from app.core.exceptions import ResourceNotFoundError
from app.repositories.operations import AuditLogRepository, IngestionJobRepository
from app.schemas.system import IngestionJobResponse, WorkerPingRequest
from app.workers.tasks import ping_worker

router = APIRouter(prefix="/system", tags=["System"])


@router.post("/worker-ping", response_model=IngestionJobResponse, status_code=status.HTTP_202_ACCEPTED)
def dispatch_worker_ping(
    payload: WorkerPingRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> IngestionJobResponse:
    """Create an IngestionJob, enqueue a Celery verification task, and optionally wait."""
    job_repo = IngestionJobRepository(db)
    audit_repo = AuditLogRepository(db)

    job = job_repo.create_job(job_type="worker_ping", total_files=0)
    async_result = ping_worker.delay(str(job.id), payload.message)
    job = job_repo.attach_task_id(job, async_result.id)
    audit_repo.record(
        action="worker.ping_dispatched",
        resource_type="ingestion_job",
        resource_id=str(job.id),
        details={"celery_task_id": async_result.id},
    )

    if payload.wait_seconds > 0:
        try:
            async_result.get(timeout=payload.wait_seconds)
            db.expire_all()
            refreshed = job_repo.get_by_id(job.id)
            if refreshed is not None:
                job = refreshed
        except Exception:
            # Leave job in queued/running state if worker did not respond within wait_seconds
            db.expire_all()
            refreshed = job_repo.get_by_id(job.id)
            if refreshed is not None:
                job = refreshed

    return IngestionJobResponse.model_validate(job)


@router.get("/jobs/{job_id}", response_model=IngestionJobResponse)
def get_job_status(
    job_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> IngestionJobResponse:
    """Retrieve current status of a background job by ID."""
    job = IngestionJobRepository(db).get_by_id(job_id)
    if job is None:
        raise ResourceNotFoundError(f"Ingestion job '{job_id}' was not found.")
    return IngestionJobResponse.model_validate(job)
