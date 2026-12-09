"""Pydantic schemas for AI provider settings, consent, and health status."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ProviderHealthResponse(BaseModel):
    """Health status for a single local or cloud AI provider."""

    provider_name: str
    available: bool
    model_name: str
    detail: str


class ProvidersStatusResponse(BaseModel):
    """Combined health and local model inventory for Ollama, OpenAI, and Remote Server."""

    ollama: ProviderHealthResponse
    openai: ProviderHealthResponse
    remote_server: ProviderHealthResponse | None = None
    ollama_models: list[str] = Field(default_factory=list)


class AISettingsResponse(BaseModel):
    """Non-secret runtime AI provider, model, chunking, and consent settings."""

    ai_mode: Literal["local", "server", "auto", "local_only", "cloud_only", "hybrid"]
    local_llm_model: str
    cloud_llm_model: str
    cloud_consent_granted: bool
    openai_key_configured: bool
    remote_server_configured: bool = False
    remote_https_enforced: bool = True
    embedding_model: str
    embedding_dimension: int
    reranker_model: str
    chunk_size_tokens: int
    chunk_overlap_tokens: int
    updated_at: datetime
    providers: ProvidersStatusResponse


class AISettingsUpdateRequest(BaseModel):
    """Mutable AI mode, model selection, consent, and chunking settings."""

    ai_mode: Literal["local", "server", "auto", "local_only", "cloud_only", "hybrid"] | None = None
    local_llm_model: str | None = Field(default=None, min_length=1, max_length=120)
    cloud_llm_model: str | None = Field(default=None, min_length=1, max_length=120)
    cloud_consent_granted: bool | None = None
    chunk_size_tokens: int | None = Field(default=None, ge=100, le=2000)
    chunk_overlap_tokens: int | None = Field(default=None, ge=0, le=500)
