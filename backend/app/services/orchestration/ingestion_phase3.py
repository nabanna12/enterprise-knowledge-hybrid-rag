"""Phase 3 orchestration: authorized folder scanning and document extraction."""

from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from sqlalchemy.orm import Session

from app.config import get_settings
from app.repositories.knowledge import DocumentRepository, KnowledgeSourceRepository
from app.repositories.operations import AuditLogRepository, IngestionJobRepository
from app.services.extraction.extractors import extract_document
from app.services.file_scanner.scanner import scan_authorized_folder

logger = logging.getLogger(__name__)


def run_source_scan_and_extraction(
    db: Session,
    source_id: uuid.UUID,
    job_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Scan an authorized folder, remove deleted files, and extract new/changed files."""
    settings = get_settings()
    source_repo = KnowledgeSourceRepository(db)
    doc_repo = DocumentRepository(db)
    job_repo = IngestionJobRepository(db)
    audit_repo = AuditLogRepository(db)

    source = source_repo.get_by_id(source_id)
    if source is None:
        if job_id:
            job_repo.mark_failed(job_id, f"KnowledgeSource {source_id} not found.")
        raise ValueError(f"KnowledgeSource {source_id} not found.")

    if source.is_paused or not source.is_enabled:
        summary = {"skipped": True, "reason": "Source is paused or disabled."}
        if job_id:
            job_repo.mark_completed(job_id, result_summary=summary)
        return summary

    if job_id:
        job_repo.mark_running(job_id)

    source_repo.update(source, status="indexing")
    summary: dict[str, Any] = {
        "total_files": 0,
        "extracted": 0,
        "skipped_unchanged": 0,
        "empty": 0,
        "failed": 0,
        "removed": 0,
        "skipped_unsupported": 0,
        "skipped_oversized": 0,
    }

    try:
        scan_result = scan_authorized_folder(
            source.folder_path,
            max_file_size_mb=settings.MAX_FILE_SIZE_MB,
        )
        summary["total_files"] = len(scan_result.supported_files)
        summary["skipped_unsupported"] = len(scan_result.skipped_unsupported)
        summary["skipped_oversized"] = len(scan_result.skipped_oversized)

        if job_id:
            job = job_repo.get_by_id(job_id)
            if job is not None:
                job.total_files = len(scan_result.supported_files)
                db.commit()

        discovered_paths = {str(sf.file_path) for sf in scan_result.supported_files}
        for existing_doc in doc_repo.list_by_source(source.id):
            if existing_doc.file_path not in discovered_paths:
                doc_repo.delete(existing_doc)
                summary["removed"] += 1

        processed = 0
        failed = 0
        for sf in scan_result.supported_files:
            # Respect pause flag mid-batch if user pauses indexing
            db.refresh(source)
            if source.is_paused or not source.is_enabled:
                summary["paused_mid_run"] = True
                break

            existing = doc_repo.get_by_source_and_path(source.id, str(sf.file_path))
            if (
                existing is not None
                and existing.file_hash == sf.sha256_hash
                and existing.extraction_status == "completed"
            ):
                summary["skipped_unchanged"] += 1
                processed += 1
                continue

            extraction = extract_document(
                sf.file_path,
                max_file_size_mb=settings.MAX_FILE_SIZE_MB,
                tesseract_cmd=settings.TESSERACT_CMD,
            )

            doc_repo.upsert_document(
                source_id=source.id,
                file_name=sf.file_name,
                file_path=str(sf.file_path),
                file_extension=sf.extension,
                mime_type=sf.mime_type,
                file_size_bytes=sf.size_bytes,
                file_hash=sf.sha256_hash,
                file_modified_at=sf.modified_at,
                page_count=extraction.page_count,
                title=extraction.title,
                author=extraction.author,
                doc_metadata=extraction.to_metadata_dict(),
                extraction_status=extraction.status,
                error_message=extraction.error_message,
            )

            if extraction.status == "completed":
                summary["extracted"] += 1
            elif extraction.status == "empty":
                summary["empty"] += 1
            else:
                summary["failed"] += 1
                failed += 1
            processed += 1

            if job_id:
                job = job_repo.get_by_id(job_id)
                if job is not None:
                    job.processed_files = processed
                    job.failed_files = failed
                    db.commit()

        source_repo.update(
            source,
            status="paused" if source.is_paused else "idle",
            last_indexed_at=datetime.now(timezone.utc),
        )
        if job_id:
            job_repo.mark_completed(job_id, result_summary=summary)

        audit_repo.record(
            action="source.scan_completed",
            resource_type="knowledge_source",
            resource_id=str(source.id),
            details=summary,
        )
        return summary
    except Exception as exc:
        logger.exception("Source scan failed for source_id=%s", source_id)
        source_repo.update(source, status="error")
        if job_id:
            job_repo.mark_failed(job_id, str(exc))
        audit_repo.record(
            action="source.scan_failed",
            resource_type="knowledge_source",
            resource_id=str(source.id),
            status="failed",
            details={"error": str(exc)},
        )
        raise
