"""Authenticated Watchdog monitoring and periodic reconciliation API endpoints."""

from fastapi import APIRouter, status

from app.api.dependencies import DbSession, LocalAuthToken
from app.monitoring.watcher import get_watcher_manager
from app.repositories.operations import AuditLogRepository, IngestionJobRepository
from app.schemas.monitoring import MonitoringStatusResponse, ReconcileRequest, ReconcileResponse
from app.services.orchestration.ingestion import reconcile_all_sources
from app.workers.tasks import reconcile_sources_task

router = APIRouter(prefix="/monitoring", tags=["File Monitoring"])


@router.get("/status", response_model=MonitoringStatusResponse)
def get_monitoring_status(
    _: LocalAuthToken,
) -> MonitoringStatusResponse:
    """Return current Watchdog monitor state, watched folders, and queue counters."""
    return MonitoringStatusResponse(**get_watcher_manager().status())


@router.post("/start", response_model=MonitoringStatusResponse)
def start_monitoring(
    db: DbSession,
    _: LocalAuthToken,
) -> MonitoringStatusResponse:
    """Start the Watchdog observer and watch all enabled auto-sync folders."""
    state = get_watcher_manager().start(db)
    AuditLogRepository(db).record(
        action="monitoring.started",
        resource_type="monitoring",
        details={"watched_count": state["watched_count"]},
    )
    return MonitoringStatusResponse(**state)


@router.post("/stop", response_model=MonitoringStatusResponse)
def stop_monitoring(
    db: DbSession,
    _: LocalAuthToken,
) -> MonitoringStatusResponse:
    """Stop the Watchdog observer and cancel pending debounced file events."""
    state = get_watcher_manager().stop()
    AuditLogRepository(db).record(
        action="monitoring.stopped",
        resource_type="monitoring",
    )
    return MonitoringStatusResponse(**state)


@router.post("/refresh", response_model=MonitoringStatusResponse)
def refresh_monitoring(
    db: DbSession,
    _: LocalAuthToken,
) -> MonitoringStatusResponse:
    """Synchronize Watchdog folder watches with current enabled/paused sources."""
    state = get_watcher_manager().refresh_watches(db)
    return MonitoringStatusResponse(**state)


@router.post(
    "/reconcile",
    response_model=ReconcileResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_reconciliation(
    payload: ReconcileRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> ReconcileResponse:
    """Reconcile all enabled auto-sync sources via SHA-256 hash and deletion checks."""
    job_repo = IngestionJobRepository(db)
    job = job_repo.create_job(job_type="reconcile_sources")
    AuditLogRepository(db).record(
        action="monitoring.reconcile_triggered",
        resource_type="ingestion_job",
        resource_id=str(job.id),
        details={"run_async": payload.run_async},
    )

    if not payload.run_async:
        job_repo.mark_running(job.id)
        summary = reconcile_all_sources(db)
        job_repo.mark_completed(job.id, result_summary=summary)
        return ReconcileResponse(
            status="completed",
            job_id=job.id,
            sources_reconciled=summary["sources_reconciled"],
            results=summary["results"],
        )

    async_result = reconcile_sources_task.delay(str(job.id))
    job_repo.attach_task_id(job, async_result.id)
    if payload.wait_seconds > 0:
        try:
            async_result.get(timeout=payload.wait_seconds)
        except Exception:
            pass
        db.expire_all()
        refreshed = job_repo.get_by_id(job.id)
        if refreshed is not None and refreshed.status == "completed":
            summary = refreshed.result_summary
            return ReconcileResponse(
                status="completed",
                job_id=refreshed.id,
                sources_reconciled=int(summary.get("sources_reconciled", 0)),
                results=list(summary.get("results", [])),
            )

    return ReconcileResponse(status="queued", job_id=job.id)
