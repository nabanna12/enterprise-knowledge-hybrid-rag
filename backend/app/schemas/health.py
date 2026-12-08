"""Pydantic schemas for health and readiness endpoints."""

from typing import Literal

from pydantic import BaseModel


class ComponentStatus(BaseModel):
    """Health state of an individual infrastructure dependency."""

    status: Literal["up", "down", "unavailable"]
    detail: str | None = None


class HealthResponse(BaseModel):
    """Top-level health response returned by /api/v1/health."""

    status: Literal["ok", "degraded"]
    app_name: str
    environment: str
    components: dict[str, ComponentStatus]


class DetailedHealthResponse(HealthResponse):
    """Authenticated detailed health response including non-secret runtime metadata."""

    ai_mode: str
    embedding_model: str
    embedding_dimension: int
    openai_consent_granted: bool
    openai_key_configured: bool
