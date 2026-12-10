"""Pydantic schemas for unified dual-mode inference, capabilities, and diagnostics."""

from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field

from app.schemas.chat import CitationResponse
from app.schemas.search import SearchFiltersSchema
from app.schemas.settings import ProviderHealthResponse


class InferenceGenerateRequest(BaseModel):
    """Unified RAG inference request supporting single-shot and SSE streaming modes."""

    query: str = Field(..., min_length=1, max_length=4000)
    mode: (
        Literal["local", "cloud", "server", "auto", "local_only", "cloud_only", "hybrid"] | None
    ) = None
    stream: bool = False
    allow_remote: bool | None = None
    allow_local_fallback: bool = False
    conversation_id: uuid.UUID | None = None
    retrieval_mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=20)
    candidate_k: int = Field(default=20, ge=5, le=60)
    use_reranker: bool = True
    temperature: float = Field(default=0.1, ge=0.0, le=1.5)
    max_tokens: int = Field(default=768, ge=32, le=4096)
    filters: SearchFiltersSchema = Field(default_factory=SearchFiltersSchema)
    request_id: str | None = Field(default=None, max_length=128)


class InferenceGenerateResponse(BaseModel):
    """Single-shot dual-mode inference response with retrieval/generation telemetry and citations."""

    request_id: str
    status: Literal["success", "interrupted", "failed"]
    mode: Literal["local", "cloud", "server", "auto"]
    provider: Literal["local", "cloud", "server", "none"]
    provider_name: str | None = None
    provider_label: str = "Local AI"
    model: str | None
    answer: str
    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    insufficient_evidence: bool
    grounding_reason: str
    route_reason: str
    fallback_used: bool
    fallback_notice: str | None = None
    retrieval_ms: int
    rerank_ms: int
    load_duration_ms: int
    first_token_ms: int
    generation_time_ms: int
    total_time_ms: int
    token_usage: dict[str, Any] = Field(default_factory=dict)
    tokens_per_second: float = 0.0
    citations: list[CitationResponse] = Field(default_factory=list)


class InstalledOllamaModelSchema(BaseModel):
    name: str
    size_gb: float
    parameter_size: str | None = None
    quantization_level: str | None = None
    is_loaded: bool = False


class CapabilitiesResponse(BaseModel):
    """Device hardware, acceleration, and Ollama model suitability snapshot."""

    os_name: str
    architecture: str
    cpu_cores: int
    total_ram_gb: float | None = None
    available_ram_gb: float | None = None
    memory_load_percent: int | None = None
    cpu_load_1m: float | None = None
    gpu_available: bool = False
    gpu_name: str | None = None
    gpu_vram_mb: int | None = None
    acceleration_backend: str = "cpu"
    ollama_installed: bool = False
    ollama_running: bool = False
    configured_model: str
    configured_model_available: bool = False
    configured_model_loaded: bool = False
    configured_model_size_gb: float | None = None
    estimated_required_ram_gb: float | None = None
    local_suitable: bool = False
    suitability_reason: str
    recommended_model: str
    recommended_num_ctx: int
    recommended_num_thread: int
    installed_models: list[InstalledOllamaModelSchema] = Field(default_factory=list)
    local_health: ProviderHealthResponse
    remote_health: ProviderHealthResponse


class InferenceDiagnosticsResponse(BaseModel):
    """Non-sensitive inference diagnostics, telemetry, circuit breakers, and privacy posture."""

    active_mode: Literal["local", "cloud", "server", "auto"]
    privacy_mode: Literal["local_only", "remote_permitted"]
    remote_https_enforced: bool
    remote_payload_encryption_enabled: bool
    providers: dict[str, ProviderHealthResponse]
    circuit_breaker: dict[str, dict[str, Any]]
    telemetry: dict[str, Any]
    capabilities: CapabilitiesResponse
