"""Knowledge source folder authorization, management, and scan trigger endpoints."""

from pathlib import Path
import uuid

from fastapi import APIRouter, status
from sqlalchemy import select

from app.api.dependencies import DbSession, LocalAuthToken
from app.core.exceptions import AppError, ConflictError, ResourceNotFoundError
from app.core.security import resolve_authorized_path
from app.models.organization import Organization
from app.monitoring.watcher import get_watcher_manager
from app.repositories.knowledge import KnowledgeSourceRepository
from app.repositories.operations import AuditLogRepository, IngestionJobRepository
from app.schemas.knowledge import (
    KnowledgeSourceCreate,
    KnowledgeSourceResponse,
    KnowledgeSourceUpdate,
    ScanTriggerRequest,
)
from app.schemas.system import IngestionJobResponse
from app.services.orchestration.ingestion_phase3 import run_source_scan_and_extraction
from app.workers.tasks import scan_and_extract_source

router = APIRouter(prefix="/sources", tags=["Knowledge Sources"])


def _to_response(repo: KnowledgeSourceRepository, source) -> KnowledgeSourceResponse:
    return KnowledgeSourceResponse(
        id=source.id,
        organization_id=source.organization_id,
        name=source.name,
        folder_path=source.folder_path,
        is_enabled=source.is_enabled,
        is_paused=source.is_paused,
        auto_sync=source.auto_sync,
        status=source.status,
        document_count=repo.count_documents(source.id),
        last_indexed_at=source.last_indexed_at,
        created_at=source.created_at,
        updated_at=source.updated_at,
    )


@router.get("", response_model=list[KnowledgeSourceResponse])
def list_sources(db: DbSession, _: LocalAuthToken) -> list[KnowledgeSourceResponse]:
    """List all authorized local knowledge source folders."""
    repo = KnowledgeSourceRepository(db)
    return [_to_response(repo, s) for s in repo.list_all()]


@router.post("", response_model=KnowledgeSourceResponse, status_code=status.HTTP_201_CREATED)
def add_source(
    payload: KnowledgeSourceCreate,
    db: DbSession,
    _: LocalAuthToken,
) -> KnowledgeSourceResponse:
    """Authorize a local folder on disk as a knowledge source."""
    raw = payload.folder_path.strip()
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise AppError("Folder path must be an absolute path.", details={"folder_path": raw})

    resolved = resolve_authorized_path(candidate, [candidate])
    if not resolved.exists() or not resolved.is_dir():
        raise AppError(
            "Authorized folder path does not exist or is not a directory.",
            details={"folder_path": str(resolved)},
        )

    repo = KnowledgeSourceRepository(db)
    existing = repo.get_by_folder_path(str(resolved))
    if existing is not None:
        raise ConflictError(
            "This folder is already registered as a knowledge source.",
            details={"source_id": str(existing.id)},
        )

    org = db.execute(
        select(Organization).where(Organization.slug == "local-workspace")
    ).scalar_one_or_none()
    if org is None:
        raise AppError("Default local organization is not initialized.")

    display_name = (payload.name or resolved.name or str(resolved)).strip()
    source = repo.create(
        organization_id=org.id,
        name=display_name,
        folder_path=str(resolved),
        auto_sync=payload.auto_sync,
    )

    AuditLogRepository(db).record(
        action="source.authorized",
        resource_type="knowledge_source",
        resource_id=str(source.id),
        details={"folder_path": source.folder_path},
    )
    get_watcher_manager().refresh_watches(db)
    return _to_response(repo, source)


@router.get("/{source_id}", response_model=KnowledgeSourceResponse)
def get_source(
    source_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> KnowledgeSourceResponse:
    """Get details for a single knowledge source."""
    repo = KnowledgeSourceRepository(db)
    source = repo.get_by_id(source_id)
    if source is None:
        raise ResourceNotFoundError(f"Knowledge source '{source_id}' was not found.")
    return _to_response(repo, source)


@router.patch("/{source_id}", response_model=KnowledgeSourceResponse)
def update_source(
    source_id: uuid.UUID,
    payload: KnowledgeSourceUpdate,
    db: DbSession,
    _: LocalAuthToken,
) -> KnowledgeSourceResponse:
    """Update knowledge source configuration or pause/resume flags."""
    repo = KnowledgeSourceRepository(db)
    source = repo.get_by_id(source_id)
    if source is None:
        raise ResourceNotFoundError(f"Knowledge source '{source_id}' was not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "is_paused" in updates:
        updates["status"] = "paused" if updates["is_paused"] else "idle"

    source = repo.update(source, **updates)
    AuditLogRepository(db).record(
        action="source.updated",
        resource_type="knowledge_source",
        resource_id=str(source.id),
        details=updates,
    )
    get_watcher_manager().refresh_watches(db)
    return _to_response(repo, source)


@router.post("/{source_id}/pause", response_model=KnowledgeSourceResponse)
def pause_source(
    source_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> KnowledgeSourceResponse:
    """Pause indexing for a knowledge source."""
    repo = KnowledgeSourceRepository(db)
    source = repo.get_by_id(source_id)
    if source is None:
        raise ResourceNotFoundError(f"Knowledge source '{source_id}' was not found.")
    source = repo.update(source, is_paused=True, status="paused")
    AuditLogRepository(db).record(
        action="source.paused",
        resource_type="knowledge_source",
        resource_id=str(source.id),
    )
    get_watcher_manager().refresh_watches(db)
    return _to_response(repo, source)


@router.post("/{source_id}/resume", response_model=KnowledgeSourceResponse)
def resume_source(
    source_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> KnowledgeSourceResponse:
    """Resume indexing for a paused knowledge source."""
    repo = KnowledgeSourceRepository(db)
    source = repo.get_by_id(source_id)
    if source is None:
        raise ResourceNotFoundError(f"Knowledge source '{source_id}' was not found.")
    source = repo.update(source, is_paused=False, status="idle")
    AuditLogRepository(db).record(
        action="source.resumed",
        resource_type="knowledge_source",
        resource_id=str(source.id),
    )
    get_watcher_manager().refresh_watches(db)
    return _to_response(repo, source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_source(
    source_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> None:
    """Remove an authorized knowledge source and cascade-delete its indexed records."""
    repo = KnowledgeSourceRepository(db)
    source = repo.get_by_id(source_id)
    if source is None:
        raise ResourceNotFoundError(f"Knowledge source '{source_id}' was not found.")

    folder_path = source.folder_path
    repo.delete(source)
    get_watcher_manager().refresh_watches(db)
    AuditLogRepository(db).record(
        action="source.removed",
        resource_type="knowledge_source",
        resource_id=str(source_id),
        details={"folder_path": folder_path},
    )


@router.post(
    "/{source_id}/scan",
    response_model=IngestionJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def scan_source(
    source_id: uuid.UUID,
    payload: ScanTriggerRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> IngestionJobResponse:
    """Trigger scanning and document extraction for an authorized knowledge source."""
    source_repo = KnowledgeSourceRepository(db)
    source = source_repo.get_by_id(source_id)
    if source is None:
        raise ResourceNotFoundError(f"Knowledge source '{source_id}' was not found.")
    if source.is_paused or not source.is_enabled:
        raise ConflictError("Knowledge source is paused or disabled; resume it before scanning.")

    job_repo = IngestionJobRepository(db)
    job = job_repo.create_job(job_type="scan_and_extract", knowledge_source_id=source.id)

    AuditLogRepository(db).record(
        action="source.scan_triggered",
        resource_type="knowledge_source",
        resource_id=str(source.id),
        details={"job_id": str(job.id), "run_async": payload.run_async},
    )

    if not payload.run_async:
        run_source_scan_and_extraction(
            db,
            source.id,
            job.id,
            force_reindex=payload.force_reindex,
        )
        db.expire_all()
        refreshed = job_repo.get_by_id(job.id)
        return IngestionJobResponse.model_validate(refreshed or job)

    async_result = scan_and_extract_source.delay(
        str(source.id),
        str(job.id),
        payload.force_reindex,
    )
    job = job_repo.attach_task_id(job, async_result.id)

    if payload.wait_seconds > 0:
        try:
            async_result.get(timeout=payload.wait_seconds)
        except Exception:
            pass
        db.expire_all()
        refreshed = job_repo.get_by_id(job.id)
        if refreshed is not None:
            job = refreshed

    return IngestionJobResponse.model_validate(job)
