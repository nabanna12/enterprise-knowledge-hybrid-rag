"""Pydantic schemas for Watchdog file monitoring and incremental reconciliation."""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, Field


class WatchedSourceSchema(BaseModel):
    """Single authorized folder actively monitored by Watchdog."""

    source_id: uuid.UUID
    name: str
    folder_path: str


class MonitoringStatusResponse(BaseModel):
    """Runtime status of the Watchdog folder monitor and debounce queue."""

    running: bool
    dispatch_mode: str
    debounce_seconds: float
    watched_count: int
    watched_sources: list[WatchedSourceSchema] = Field(default_factory=list)
    pending_events: int
    events_dispatched: int
    last_event_at: datetime | None = None


class ReconcileRequest(BaseModel):
    """Trigger periodic/on-demand hash reconciliation across active auto-sync sources."""

    run_async: bool = False
    wait_seconds: float = Field(default=0.0, ge=0.0, le=30.0)


class ReconcileResponse(BaseModel):
    """Result of synchronous or queued source reconciliation."""

    status: str
    job_id: uuid.UUID | None = None
    sources_reconciled: int = 0
    results: list[dict[str, Any]] = Field(default_factory=list)
