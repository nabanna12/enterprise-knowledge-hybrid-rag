"""API endpoints for unified dual-mode inference, SSE streaming, capabilities, and diagnostics."""

import asyncio
from collections.abc import AsyncIterator
import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import LocalAuthToken
from app.config import get_settings
from app.core.exceptions import AppError
from app.core.provider_state import load_cloud_provider_state
from app.database import get_db
from app.repositories.operations import ModelConfigRepository
from app.schemas.chat import CitationResponse
from app.schemas.inference import (
    CapabilitiesResponse,
    InferenceDiagnosticsResponse,
    InferenceGenerateRequest,
    InferenceGenerateResponse,
    InstalledOllamaModelSchema,
)
from app.schemas.settings import ProviderHealthResponse
from app.services.ai_providers.groq_provider import GroqProvider
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider
from app.services.inference.capabilities import CapabilityDetectionService
from app.services.inference.reliability import get_default_circuit_breaker
from app.services.inference.service import (
    InferenceStreamEvent,
    UnifiedInferenceRequest,
    UnifiedInferenceService,
    normalize_inference_mode,
)
from app.services.inference.telemetry import get_default_telemetry
from app.services.retrieval.models import RetrievalFilters

router = APIRouter(prefix="/inference", tags=["inference"])


def get_unified_inference_service() -> UnifiedInferenceService:
    """FastAPI dependency returning configured UnifiedInferenceService (overridable in tests)."""
    return UnifiedInferenceService()


def _format_sse(event: InferenceStreamEvent) -> str:
    payload = json.dumps(event.data, separators=(",", ":"))
    return f"event: {event.event}\ndata: {payload}\n\n"


def _build_capabilities_payload(
    db: Session,
    *,
    service: UnifiedInferenceService | None = None,
) -> CapabilitiesResponse:
    settings = get_settings()
    cfg = ModelConfigRepository(db).get_active()
    local_model = cfg.local_llm_model if cfg is not None else settings.OLLAMA_MODEL
    consent = (
        bool(cfg.cloud_consent_granted)
        if cfg is not None
        else bool(settings.REMOTE_LLM_CONSENT_GRANTED)
    )
    runtime_state = load_cloud_provider_state()
    raw_cloud_model = cfg.cloud_llm_model if cfg is not None else settings.GROQ_MODEL
    groq_model = (
        settings.GROQ_MODEL
        if not raw_cloud_model or raw_cloud_model.startswith("gpt-")
        else raw_cloud_model
    )

    ollama = (service._ollama_override if service else None) or OllamaProvider(model_name=local_model)
    if service and service._groq_override is not None:
        remote: Any = service._groq_override
        remote_health = remote.health_check(verify_remote=False)
    elif service and service._remote_override is not None:
        remote = service._remote_override
        remote_health = remote.health_check(verify_remote=True)
    elif runtime_state.cloud_provider == "remote" and settings.REMOTE_LLM_BASE_URL.strip():
        remote = RemoteFastAPIProvider(consent_granted=consent)
        remote_health = remote.health_check(verify_remote=True)
    else:
        remote = GroqProvider(
            base_url=runtime_state.groq_base_url,
            model_name=groq_model,
            consent_granted=consent,
            enabled=runtime_state.groq_enabled,
            known_available_models=runtime_state.last_fetched_models,
        )
        remote_health = remote.health_check(verify_remote=False)

    cap_svc = (service._capability_service if service and service._capability_service is not None else CapabilityDetectionService())

    report = cap_svc.assess(ollama_provider=ollama, model_name=local_model)
    local_health = ollama.health_check()

    return CapabilitiesResponse(
        os_name=report.os_name,
        architecture=report.architecture,
        cpu_cores=report.cpu_cores,
        total_ram_gb=report.total_ram_gb,
        available_ram_gb=report.available_ram_gb,
        memory_load_percent=report.memory_load_percent,
        cpu_load_1m=report.cpu_load_1m,
        gpu_available=report.gpu_available,
        gpu_name=report.gpu_name,
        gpu_vram_mb=report.gpu_vram_mb,
        acceleration_backend=report.acceleration_backend,
        ollama_installed=report.ollama_installed,
        ollama_running=report.ollama_running,
        configured_model=report.configured_model,
        configured_model_available=report.configured_model_available,
        configured_model_loaded=report.configured_model_loaded,
        configured_model_size_gb=report.configured_model_size_gb,
        estimated_required_ram_gb=report.estimated_required_ram_gb,
        local_suitable=report.local_suitable,
        suitability_reason=report.suitability_reason,
        recommended_model=report.recommended_model,
        recommended_num_ctx=report.recommended_num_ctx,
        recommended_num_thread=report.recommended_num_thread,
        installed_models=[InstalledOllamaModelSchema(**m) for m in report.installed_models],
        local_health=ProviderHealthResponse(
            provider_name=local_health.provider_name,
            available=local_health.available,
            model_name=local_health.model_name,
            detail=local_health.detail,
        ),
        remote_health=ProviderHealthResponse(
            provider_name=remote_health.provider_name,
            available=remote_health.available,
            model_name=remote_health.model_name,
            detail=remote_health.detail,
        ),
    )


@router.post("/generate")
async def generate_inference(
    payload: InferenceGenerateRequest,
    request: Request,
    _token: LocalAuthToken,
    db: Session = Depends(get_db),
    service: UnifiedInferenceService = Depends(get_unified_inference_service),
) -> Any:
    """Execute unified dual-mode RAG inference in single-shot JSON or SSE streaming mode."""
    filters = RetrievalFilters(
        source_ids=payload.filters.source_ids,
        file_extensions=payload.filters.file_extensions,
        date_from=payload.filters.date_from,
        date_to=payload.filters.date_to,
    )
    req = UnifiedInferenceRequest(
        query=payload.query,
        mode=payload.mode,
        stream=payload.stream,
        allow_remote=payload.allow_remote,
        allow_local_fallback=payload.allow_local_fallback,
        conversation_id=payload.conversation_id,
        retrieval_mode=payload.retrieval_mode,
        top_k=payload.top_k,
        candidate_k=payload.candidate_k,
        use_reranker=payload.use_reranker,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        filters=filters,
        request_id=payload.request_id,
    )

    if not payload.stream:
        result = service.generate(db, req)
        return InferenceGenerateResponse(
            request_id=result.request_id,
            status=result.status,
            mode=result.mode,
            provider=result.provider,
            provider_name=result.provider_name,
            provider_label=result.provider_label,
            model=result.model,
            answer=result.answer,
            conversation_id=result.conversation_id,
            user_message_id=result.user_message_id,
            assistant_message_id=result.assistant_message_id,
            insufficient_evidence=result.insufficient_evidence,
            grounding_reason=result.grounding_reason,
            route_reason=result.route_reason,
            fallback_used=result.fallback_used,
            fallback_notice=result.fallback_notice,
            retrieval_ms=result.retrieval_ms,
            rerank_ms=result.rerank_ms,
            load_duration_ms=result.load_duration_ms,
            first_token_ms=result.first_token_ms,
            generation_time_ms=result.generation_time_ms,
            total_time_ms=result.total_time_ms,
            token_usage=result.token_usage,
            tokens_per_second=result.tokens_per_second,
            citations=[
                CitationResponse(
                    id=c.id or c.chunk_id,
                    reference_number=c.reference_number,
                    document_id=c.document_id,
                    chunk_id=c.chunk_id,
                    file_name_snapshot=c.file_name_snapshot,
                    file_path_snapshot=c.file_path_snapshot,
                    page_number=c.page_number,
                    relevance_score=c.relevance_score,
                    excerpt=c.excerpt,
                )
                for c in result.citations
            ],
        )

    cancelled_flag = {"value": False}
    stream_end = object()

    async def sse_generator() -> AsyncIterator[str]:
        iterator = iter(
            service.generate_stream(
                db,
                req,
                is_cancelled=lambda: cancelled_flag["value"],
            )
        )
        try:
            while True:
                if await request.is_disconnected():
                    cancelled_flag["value"] = True
                ev = await asyncio.to_thread(next, iterator, stream_end)
                if ev is stream_end:
                    break
                yield _format_sse(ev)  # type: ignore[arg-type]
                if cancelled_flag["value"]:
                    break
        except AppError as exc:
            yield _format_sse(
                InferenceStreamEvent(
                    event="error",
                    data={
                        "status": "failed",
                        "code": exc.code,
                        "message": exc.message,
                        "details": exc.details,
                    },
                )
            )
        except asyncio.CancelledError:
            cancelled_flag["value"] = True
            raise

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/capabilities", response_model=CapabilitiesResponse)
def get_inference_capabilities(
    _token: LocalAuthToken,
    db: Session = Depends(get_db),
    service: UnifiedInferenceService = Depends(get_unified_inference_service),
) -> CapabilitiesResponse:
    """Return host RAM/CPU/GPU capabilities and local/remote AI suitability."""
    return _build_capabilities_payload(db, service=service)


@router.get("/diagnostics", response_model=InferenceDiagnosticsResponse)
def get_inference_diagnostics(
    _token: LocalAuthToken,
    db: Session = Depends(get_db),
    service: UnifiedInferenceService = Depends(get_unified_inference_service),
) -> InferenceDiagnosticsResponse:
    """Return non-sensitive inference diagnostics, circuit breaker states, and telemetry."""
    settings = get_settings()
    cfg = ModelConfigRepository(db).get_active()
    active_mode = normalize_inference_mode(cfg.ai_mode if cfg is not None else settings.AI_MODE)
    remote_permitted = (
        bool(cfg.cloud_consent_granted)
        if cfg is not None
        else bool(settings.REMOTE_LLM_CONSENT_GRANTED)
    )

    caps = _build_capabilities_payload(db, service=service)
    cb = (service._circuit_breaker if service._circuit_breaker is not None else get_default_circuit_breaker())
    telemetry = (service._telemetry if service._telemetry is not None else get_default_telemetry())

    return InferenceDiagnosticsResponse(
        active_mode=active_mode,
        privacy_mode="remote_permitted" if remote_permitted and active_mode != "local" else "local_only",
        remote_https_enforced=not settings.REMOTE_LLM_ALLOW_INSECURE_HTTP,
        remote_payload_encryption_enabled=bool(settings.REMOTE_LLM_PAYLOAD_ENCRYPTION_KEY.strip()),
        providers={
            "local": caps.local_health,
            "server": caps.remote_health,
        },
        circuit_breaker=cb.get_status(),
        telemetry=telemetry.snapshot(),
        capabilities=caps,
    )
