"""Pydantic schemas for system/worker job verification endpoints."""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, Field


class WorkerPingRequest(BaseModel):
    """Payload to dispatch a Celery background verification task."""

    message: str = Field(default="ping", min_length=1, max_length=200)
    wait_seconds: float = Field(default=5.0, ge=0.0, le=30.0)


class IngestionJobResponse(BaseModel):
    """Serialized ingestion or background verification job record."""

    id: uuid.UUID
    celery_task_id: str | None
    job_type: str
    status: str
    total_files: int
    processed_files: int
    failed_files: int
    retry_count: int
    result_summary: dict[str, Any]
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
