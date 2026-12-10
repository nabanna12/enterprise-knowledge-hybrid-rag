"""Repositories for operational persistence (jobs and audit logs)."""

from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.operations import AuditLog, IngestionJob, ModelConfig
from app.models.organization import Organization


class IngestionJobRepository:
    """Data access helpers for IngestionJob records."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def create_job(
        self,
        job_type: str,
        knowledge_source_id: uuid.UUID | None = None,
        total_files: int = 0,
    ) -> IngestionJob:
        job = IngestionJob(
            knowledge_source_id=knowledge_source_id,
            job_type=job_type,
            status="queued",
            total_files=total_files,
        )
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)
        return job

    def attach_task_id(self, job: IngestionJob, task_id: str) -> IngestionJob:
        job.celery_task_id = task_id
        self.db.commit()
        self.db.refresh(job)
        return job

    def get_by_id(self, job_id: uuid.UUID) -> IngestionJob | None:
        return self.db.execute(
            select(IngestionJob).where(IngestionJob.id == job_id)
        ).scalar_one_or_none()

    def mark_running(self, job_id: uuid.UUID) -> IngestionJob | None:
        job = self.get_by_id(job_id)
        if job is None:
            return None
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_completed(
        self,
        job_id: uuid.UUID,
        result_summary: dict[str, Any] | None = None,
    ) -> IngestionJob | None:
        job = self.get_by_id(job_id)
        if job is None:
            return None
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        if result_summary is not None:
            job.result_summary = result_summary
        self.db.commit()
        self.db.refresh(job)
        return job

    def mark_failed(self, job_id: uuid.UUID, error_message: str) -> IngestionJob | None:
        job = self.get_by_id(job_id)
        if job is None:
            return None
        job.status = "failed"
        job.error_message = error_message
        job.completed_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(job)
        return job


class AuditLogRepository:
    """Data access helpers for AuditLog records."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def record(
        self,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        status: str = "success",
        details: dict[str, Any] | None = None,
        user_id: uuid.UUID | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            status=status,
            details=details or {},
        )
        self.db.add(entry)
        self.db.commit()
        self.db.refresh(entry)
        return entry


class ModelConfigRepository:
    """Data access helpers for active AI provider and chunking configuration."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_active(self) -> ModelConfig | None:
        return self.db.execute(
            select(ModelConfig)
            .where(ModelConfig.is_active.is_(True))
            .order_by(ModelConfig.updated_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    def get_or_create_active(self) -> ModelConfig:
        existing = self.get_active()
        if existing is not None:
            return existing

        settings = get_settings()
        org = self.db.execute(
            select(Organization).where(Organization.slug == "local-workspace")
        ).scalar_one_or_none()
        if org is None:
            org = Organization(name="Local Workspace", slug="local-workspace")
            self.db.add(org)
            self.db.flush()

        cfg = ModelConfig(
            organization_id=org.id,
            name="Default Local Profile",
            ai_mode=settings.AI_MODE,
            embedding_model=settings.EMBEDDING_MODEL_NAME,
            embedding_dimension=settings.EMBEDDING_DIMENSION,
            reranker_model=settings.RERANKER_MODEL_NAME,
            local_llm_model=settings.OLLAMA_MODEL,
            cloud_llm_model=(
                settings.GROQ_MODEL
                if settings.CLOUD_PROVIDER == "groq"
                else (
                    settings.REMOTE_LLM_MODEL
                    if settings.CLOUD_PROVIDER == "remote"
                    else settings.OPENAI_MODEL
                )
            ),
            cloud_consent_granted=settings.OPENAI_CONSENT_GRANTED,
            chunk_size_tokens=settings.CHUNK_SIZE_TOKENS,
            chunk_overlap_tokens=settings.CHUNK_OVERLAP_TOKENS,
            is_active=True,
        )
        self.db.add(cfg)
        self.db.commit()
        self.db.refresh(cfg)
        return cfg

    def update(self, cfg: ModelConfig, **fields: Any) -> ModelConfig:
        for key, value in fields.items():
            if value is not None and hasattr(cfg, key):
                setattr(cfg, key, value)
        self.db.commit()
        self.db.refresh(cfg)
        return cfg
