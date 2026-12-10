"""Pydantic schemas for AI provider settings, consent, secret status, and health."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ProviderHealthResponse(BaseModel):
    """Health status for a single local or cloud AI provider."""

    provider_name: str
    available: bool
    model_name: str
    detail: str


class SecretStorageStatusResponse(BaseModel):
    """OS credential store status without exposing secret values."""

    available: bool
    backend_name: str
    detail: str


class ProvidersStatusResponse(BaseModel):
    """Combined health and model inventory for Ollama, Groq, OpenAI, and Remote Server."""

    ollama: ProviderHealthResponse
    openai: ProviderHealthResponse
    groq: ProviderHealthResponse | None = None
    remote_server: ProviderHealthResponse | None = None
    ollama_models: list[str] = Field(default_factory=list)


class AISettingsResponse(BaseModel):
    """Non-secret runtime AI provider, model, chunking, and consent settings."""

    ai_mode: Literal["local", "cloud", "server", "auto", "local_only", "cloud_only", "hybrid"]
    cloud_provider: Literal["groq", "remote", "openai"] = "groq"
    local_llm_model: str
    cloud_llm_model: str
    cloud_consent_granted: bool
    openai_key_configured: bool
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-20b"
    groq_enabled: bool = False
    groq_key_configured: bool = False
    groq_model_retired: bool = False
    groq_model_available: bool | None = None
    recommended_groq_model: str | None = None
    available_groq_models: list[str] = Field(default_factory=list)
    secret_storage: SecretStorageStatusResponse | None = None
    last_cloud_test: dict[str, Any] | None = None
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
    """Mutable AI mode, provider preference, model selection, consent, and chunking settings."""

    ai_mode: (
        Literal["local", "cloud", "server", "auto", "local_only", "cloud_only", "hybrid"] | None
    ) = None
    cloud_provider: Literal["groq", "remote", "openai"] | None = None
    local_llm_model: str | None = Field(default=None, min_length=1, max_length=120)
    cloud_llm_model: str | None = Field(default=None, min_length=1, max_length=120)
    groq_base_url: str | None = Field(default=None, min_length=8, max_length=300)
    groq_model: str | None = Field(default=None, min_length=1, max_length=120)
    groq_enabled: bool | None = None
    cloud_consent_granted: bool | None = None
    chunk_size_tokens: int | None = Field(default=None, ge=100, le=2000)
    chunk_overlap_tokens: int | None = Field(default=None, ge=0, le=500)


class GroqApiKeySaveRequest(BaseModel):
    """Write-only payload for saving a Groq API key in Windows Credential Manager."""

    api_key: str = Field(..., min_length=4, max_length=512)


class GroqApiKeyStatusResponse(BaseModel):
    """Masked API key presence status (never contains raw key text)."""

    configured: bool
    secret_storage: SecretStorageStatusResponse
    detail: str


class CloudConnectionTestResponse(BaseModel):
    """Result of testing cloud provider reachability and key authentication."""

    provider: str
    ok: bool
    detail: str
    model_count: int = 0
    configured_model_available: bool = False
    tested_at: str


class CloudModelInfoSchema(BaseModel):
    """Single model entry returned by cloud model discovery."""

    id: str
    owned_by: str | None = None
    context_window: int | None = None


class CloudModelsListResponse(BaseModel):
    """Discovered cloud models for user selection."""

    provider: str
    models: list[CloudModelInfoSchema] = Field(default_factory=list)


class LocalConnectionTestResponse(BaseModel):
    """Result of testing local Ollama reachability and installed models."""

    ok: bool
    model_name: str
    detail: str
    installed_models: list[str] = Field(default_factory=list)
