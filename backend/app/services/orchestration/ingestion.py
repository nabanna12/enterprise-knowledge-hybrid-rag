"""Unified Phase 3+4 ingestion orchestration: scan, extract, clean, chunk, and embed."""

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import resolve_authorized_path
from app.models.knowledge import Document
from app.models.operations import ModelConfig
from app.repositories.chunks import ChunkEmbeddingRepository
from app.repositories.knowledge import DocumentRepository, KnowledgeSourceRepository
from app.repositories.operations import AuditLogRepository, IngestionJobRepository
from app.services.chunking.chunker import chunk_pages
from app.services.embeddings.embedder import LocalEmbeddingService, get_embedding_service
from app.services.extraction.extractors import extract_document
from app.services.extraction.models import ExtractionResult
from app.services.file_scanner.scanner import (
    compute_sha256,
    inspect_authorized_file,
    scan_authorized_folder,
)
from app.services.preprocessing.cleaner import clean_extracted_pages

logger = logging.getLogger(__name__)


def _resolve_indexing_profile(db: Session) -> tuple[int, int, str, int]:
    """Read active chunking and embedding settings from ModelConfig or Settings."""
    settings = get_settings()
    cfg = db.execute(
        select(ModelConfig).where(ModelConfig.is_active.is_(True))
    ).scalar_one_or_none()
    if cfg is not None:
        return (
            cfg.chunk_size_tokens,
            cfg.chunk_overlap_tokens,
            cfg.embedding_model,
            cfg.embedding_dimension,
        )
    return (
        settings.CHUNK_SIZE_TOKENS,
        settings.CHUNK_OVERLAP_TOKENS,
        settings.EMBEDDING_MODEL_NAME,
        settings.EMBEDDING_DIMENSION,
    )


def process_extracted_document_chunks(
    db: Session,
    *,
    document: Document,
    extraction: ExtractionResult,
    chunk_size_tokens: int,
    chunk_overlap_tokens: int,
    embedder: LocalEmbeddingService,
) -> int:
    """Clean, chunk, and embed an extracted document atomically into PostgreSQL + pgvector."""
    if extraction.status != "completed" or not extraction.pages:
        return 0

    cleaned_pages = clean_extracted_pages(extraction.pages)
    chunks = chunk_pages(
        cleaned_pages,
        chunk_size_tokens=chunk_size_tokens,
        chunk_overlap_tokens=chunk_overlap_tokens,
    )
    if not chunks:
        return 0

    vectors = embedder.embed_texts([c.content for c in chunks])
    chunk_repo = ChunkEmbeddingRepository(db)
    return chunk_repo.replace_document_chunks_and_embeddings(
        document_id=document.id,
        chunks=chunks,
        vectors=vectors,
        model_name=embedder.model_name,
        model_version=embedder.model_version,
        dimension=embedder.expected_dimension,
    )


def run_source_ingestion(
    db: Session,
    source_id: uuid.UUID,
    job_id: uuid.UUID | None = None,
    *,
    force_reindex: bool = False,
    generate_embeddings: bool = True,
) -> dict[str, Any]:
    """Scan an authorized folder and run extraction, chunking, and pgvector indexing."""
    settings = get_settings()
    source_repo = KnowledgeSourceRepository(db)
    doc_repo = DocumentRepository(db)
    chunk_repo = ChunkEmbeddingRepository(db)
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

    chunk_size, chunk_overlap, model_name, expected_dim = _resolve_indexing_profile(db)
    embedder = get_embedding_service() if generate_embeddings else None
    if embedder is not None and (
        embedder.model_name != model_name or embedder.expected_dimension != expected_dim
    ):
        embedder = LocalEmbeddingService(
            model_name=model_name,
            expected_dimension=expected_dim,
            device=settings.EMBEDDING_DEVICE,
        )

    source_repo.update(source, status="indexing")
    summary: dict[str, Any] = {
        "total_files": 0,
        "extracted": 0,
        "chunks_created": 0,
        "embeddings_created": 0,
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
            db.refresh(source)
            if source.is_paused or not source.is_enabled:
                summary["paused_mid_run"] = True
                break

            existing = doc_repo.get_by_source_and_path(source.id, str(sf.file_path))
            already_indexed = (
                not force_reindex
                and existing is not None
                and existing.file_hash == sf.sha256_hash
                and existing.extraction_status == "completed"
                and (
                    not generate_embeddings
                    or chunk_repo.has_current_embeddings(existing.id, model_name)
                )
            )
            if already_indexed:
                summary["skipped_unchanged"] += 1
                processed += 1
                continue

            extraction = extract_document(
                sf.file_path,
                max_file_size_mb=settings.MAX_FILE_SIZE_MB,
                tesseract_cmd=settings.TESSERACT_CMD,
            )

            doc = doc_repo.upsert_document(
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
                if embedder is not None:
                    created_count = process_extracted_document_chunks(
                        db,
                        document=doc,
                        extraction=extraction,
                        chunk_size_tokens=chunk_size,
                        chunk_overlap_tokens=chunk_overlap,
                        embedder=embedder,
                    )
                    summary["chunks_created"] += created_count
                    summary["embeddings_created"] += created_count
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
        logger.exception("Source ingestion failed for source_id=%s", source_id)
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


def reindex_single_document(db: Session, document_id: uuid.UUID) -> dict[str, Any]:
    """Re-extract, re-chunk, and re-embed one authorized document."""
    settings = get_settings()
    doc_repo = DocumentRepository(db)
    source_repo = KnowledgeSourceRepository(db)

    doc = doc_repo.get_by_id(document_id)
    if doc is None:
        raise ValueError(f"Document {document_id} not found.")

    source = source_repo.get_by_id(doc.knowledge_source_id)
    if source is None:
        raise ValueError("Parent knowledge source not found.")

    resolved = resolve_authorized_path(doc.file_path, [source.folder_path])
    stat = resolved.stat()
    file_hash = compute_sha256(resolved)
    modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)

    extraction = extract_document(
        resolved,
        max_file_size_mb=settings.MAX_FILE_SIZE_MB,
        tesseract_cmd=settings.TESSERACT_CMD,
    )

    updated = doc_repo.upsert_document(
        source_id=source.id,
        file_name=resolved.name,
        file_path=str(resolved),
        file_extension=resolved.suffix.lower(),
        mime_type=doc.mime_type,
        file_size_bytes=stat.st_size,
        file_hash=file_hash,
        file_modified_at=modified_at,
        page_count=extraction.page_count,
        title=extraction.title,
        author=extraction.author,
        doc_metadata=extraction.to_metadata_dict(),
        extraction_status=extraction.status,
        error_message=extraction.error_message,
    )

    chunk_size, chunk_overlap, model_name, expected_dim = _resolve_indexing_profile(db)
    embedder = LocalEmbeddingService(
        model_name=model_name,
        expected_dimension=expected_dim,
        device=settings.EMBEDDING_DEVICE,
    )
    chunks_created = process_extracted_document_chunks(
        db,
        document=updated,
        extraction=extraction,
        chunk_size_tokens=chunk_size,
        chunk_overlap_tokens=chunk_overlap,
        embedder=embedder,
    )

    AuditLogRepository(db).record(
        action="document.reindexed",
        resource_type="document",
        resource_id=str(updated.id),
        details={"chunks_created": chunks_created, "extraction_status": extraction.status},
    )
    return {
        "document_id": str(updated.id),
        "extraction_status": extraction.status,
        "chunks_created": chunks_created,
        "embedding_model": model_name,
    }


def remove_authorized_file(
    db: Session,
    source_id: uuid.UUID,
    file_path: str | Path,
) -> dict[str, Any]:
    """Remove an indexed document (and cascade chunks/embeddings) after disk deletion."""
    source_repo = KnowledgeSourceRepository(db)
    doc_repo = DocumentRepository(db)
    source = source_repo.get_by_id(source_id)
    if source is None:
        return {"action": "skipped", "reason": "source_not_found", "deleted": False}

    resolved = resolve_authorized_path(file_path, [source.folder_path])
    existing = doc_repo.get_by_source_and_path(source.id, str(resolved))
    if existing is None:
        return {"action": "not_found", "file_path": str(resolved), "deleted": False}

    doc_id = str(existing.id)
    file_name = existing.file_name
    doc_repo.delete(existing)
    AuditLogRepository(db).record(
        action="document.incremental_removed",
        resource_type="document",
        resource_id=doc_id,
        details={"source_id": str(source.id), "file_name": file_name, "file_path": str(resolved)},
    )
    return {"action": "removed", "document_id": doc_id, "file_path": str(resolved), "deleted": True}


def sync_authorized_file(
    db: Session,
    source_id: uuid.UUID,
    file_path: str | Path,
    *,
    force_reindex: bool = False,
) -> dict[str, Any]:
    """Incrementally extract, chunk, and embed a created or modified authorized file."""
    settings = get_settings()
    source_repo = KnowledgeSourceRepository(db)
    doc_repo = DocumentRepository(db)
    chunk_repo = ChunkEmbeddingRepository(db)

    source = source_repo.get_by_id(source_id)
    if source is None:
        return {"action": "skipped", "reason": "source_not_found"}
    if source.is_paused or not source.is_enabled or not source.auto_sync:
        return {"action": "skipped", "reason": "source_paused_or_auto_sync_disabled"}

    status, scanned, reason = inspect_authorized_file(
        file_path,
        source.folder_path,
        max_file_size_mb=settings.MAX_FILE_SIZE_MB,
    )
    if status == "missing":
        return remove_authorized_file(db, source.id, file_path)
    if status != "supported" or scanned is None:
        return {"action": "skipped", "reason": reason or status}

    chunk_size, chunk_overlap, model_name, expected_dim = _resolve_indexing_profile(db)
    existing = doc_repo.get_by_source_and_path(source.id, str(scanned.file_path))
    if (
        not force_reindex
        and existing is not None
        and existing.file_hash == scanned.sha256_hash
        and existing.extraction_status == "completed"
        and chunk_repo.has_current_embeddings(existing.id, model_name)
    ):
        return {
            "action": "skipped_unchanged",
            "document_id": str(existing.id),
            "file_path": str(scanned.file_path),
        }

    extraction = extract_document(
        scanned.file_path,
        max_file_size_mb=settings.MAX_FILE_SIZE_MB,
        tesseract_cmd=settings.TESSERACT_CMD,
    )
    embedder: LocalEmbeddingService | None = None
    if extraction.status == "completed":
        embedder = get_embedding_service()
        if embedder.model_name != model_name or embedder.expected_dimension != expected_dim:
            embedder = LocalEmbeddingService(
                model_name=model_name,
                expected_dimension=expected_dim,
                device=settings.EMBEDDING_DEVICE,
            )
        # Ensure embedder weights are loaded before committing the Document row
        embedder._load_model()

    doc = doc_repo.upsert_document(
        source_id=source.id,
        file_name=scanned.file_name,
        file_path=str(scanned.file_path),
        file_extension=scanned.extension,
        mime_type=scanned.mime_type,
        file_size_bytes=scanned.size_bytes,
        file_hash=scanned.sha256_hash,
        file_modified_at=scanned.modified_at,
        page_count=extraction.page_count,
        title=extraction.title,
        author=extraction.author,
        doc_metadata=extraction.to_metadata_dict(),
        extraction_status=extraction.status,
        error_message=extraction.error_message,
    )

    chunks_created = 0
    if embedder is not None:
        chunks_created = process_extracted_document_chunks(
            db,
            document=doc,
            extraction=extraction,
            chunk_size_tokens=chunk_size,
            chunk_overlap_tokens=chunk_overlap,
            embedder=embedder,
        )

    source_repo.update(source, last_indexed_at=datetime.now(timezone.utc))
    AuditLogRepository(db).record(
        action="document.incremental_synced",
        resource_type="document",
        resource_id=str(doc.id),
        details={
            "source_id": str(source.id),
            "file_name": scanned.file_name,
            "extraction_status": extraction.status,
            "chunks_created": chunks_created,
        },
    )
    return {
        "action": "synced",
        "document_id": str(doc.id),
        "file_path": str(scanned.file_path),
        "extraction_status": extraction.status,
        "chunks_created": chunks_created,
    }


def reconcile_all_sources(db: Session) -> dict[str, Any]:
    """Reconcile all enabled auto-sync sources via SHA-256 hash and deletion checks."""
    source_repo = KnowledgeSourceRepository(db)
    sources = source_repo.list_all()
    results: list[dict[str, Any]] = []
    synced_sources = 0

    for source in sources:
        if source.is_paused or not source.is_enabled or not source.auto_sync:
            continue
        summary = run_source_ingestion(db, source.id, force_reindex=False)
        synced_sources += 1
        results.append({"source_id": str(source.id), "name": source.name, **summary})

    return {
        "sources_reconciled": synced_sources,
        "results": results,
    }
