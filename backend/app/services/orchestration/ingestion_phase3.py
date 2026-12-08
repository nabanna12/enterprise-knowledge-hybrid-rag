"""Backwards-compatible Phase 3 entrypoint delegating to unified ingestion orchestration."""

from typing import Any
import uuid

from sqlalchemy.orm import Session

from app.services.orchestration.ingestion import run_source_ingestion


def run_source_scan_and_extraction(
    db: Session,
    source_id: uuid.UUID,
    job_id: uuid.UUID | None = None,
    *,
    force_reindex: bool = False,
) -> dict[str, Any]:
    """Run authorized folder scan, extraction, chunking, and pgvector embedding."""
    return run_source_ingestion(
        db,
        source_id=source_id,
        job_id=job_id,
        force_reindex=force_reindex,
        generate_embeddings=True,
    )
