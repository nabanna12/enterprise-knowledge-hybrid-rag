"""Authenticated AI provider settings, consent management, and provider health endpoints."""

from fastapi import APIRouter, Query

from app.api.dependencies import AppSettings, DbSession, LocalAuthToken
from app.config import get_settings
from app.core.exceptions import AppError, CloudConsentError, ProviderUnavailableError
from app.models.operations import ModelConfig
from app.repositories.operations import AuditLogRepository, ModelConfigRepository
from app.schemas.settings import (
    AISettingsResponse,
    AISettingsUpdateRequest,
    ProviderHealthResponse,
    ProvidersStatusResponse,
)
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.openai_provider import OpenAIProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider

router = APIRouter(prefix="/settings", tags=["AI Settings"])


def _collect_provider_status(
    cfg: ModelConfig,
    *,
    verify_openai_remote: bool = False,
) -> ProvidersStatusResponse:
    ollama = OllamaProvider(model_name=cfg.local_llm_model)
    ollama_health = ollama.health_check()
    try:
        ollama_models = ollama.list_local_models()
    except Exception:
        ollama_models = []

    openai = OpenAIProvider(
        model_name=cfg.cloud_llm_model,
        consent_granted=cfg.cloud_consent_granted,
    )
    openai_health = openai.health_check(verify_remote=verify_openai_remote)

    settings = get_settings()
    remote = RemoteFastAPIProvider(
        consent_granted=bool(cfg.cloud_consent_granted or settings.REMOTE_LLM_CONSENT_GRANTED),
    )
    remote_health = remote.health_check(verify_remote=verify_openai_remote)

    return ProvidersStatusResponse(
        ollama=ProviderHealthResponse(
            provider_name=ollama_health.provider_name,
            available=ollama_health.available,
            model_name=ollama_health.model_name,
            detail=ollama_health.detail,
        ),
        openai=ProviderHealthResponse(
            provider_name=openai_health.provider_name,
            available=openai_health.available,
            model_name=openai_health.model_name,
            detail=openai_health.detail,
        ),
        remote_server=ProviderHealthResponse(
            provider_name=remote_health.provider_name,
            available=remote_health.available,
            model_name=remote_health.model_name,
            detail=remote_health.detail,
        ),
        ollama_models=ollama_models,
    )


def _serialize_settings(
    cfg: ModelConfig,
    *,
    openai_key_configured: bool,
    verify_openai_remote: bool = False,
) -> AISettingsResponse:
    settings = get_settings()
    providers = _collect_provider_status(cfg, verify_openai_remote=verify_openai_remote)
    return AISettingsResponse(
        ai_mode=cfg.ai_mode,  # type: ignore[arg-type]
        local_llm_model=cfg.local_llm_model,
        cloud_llm_model=cfg.cloud_llm_model,
        cloud_consent_granted=cfg.cloud_consent_granted,
        openai_key_configured=openai_key_configured,
        remote_server_configured=bool(
            settings.REMOTE_LLM_BASE_URL.strip() and settings.REMOTE_LLM_API_KEY.strip()
        ),
        remote_https_enforced=not settings.REMOTE_LLM_ALLOW_INSECURE_HTTP,
        embedding_model=cfg.embedding_model,
        embedding_dimension=cfg.embedding_dimension,
        reranker_model=cfg.reranker_model,
        chunk_size_tokens=cfg.chunk_size_tokens,
        chunk_overlap_tokens=cfg.chunk_overlap_tokens,
        updated_at=cfg.updated_at,
        providers=providers,
    )


@router.get("", response_model=AISettingsResponse)
def get_ai_settings(
    db: DbSession,
    settings: AppSettings,
    _: LocalAuthToken,
) -> AISettingsResponse:
    """Return active AI provider, model, chunking, and privacy consent settings (never secrets)."""
    cfg = ModelConfigRepository(db).get_or_create_active()
    return _serialize_settings(
        cfg,
        openai_key_configured=bool(settings.OPENAI_API_KEY.strip()),
    )


@router.patch("", response_model=AISettingsResponse)
def update_ai_settings(
    payload: AISettingsUpdateRequest,
    db: DbSession,
    settings: AppSettings,
    _: LocalAuthToken,
) -> AISettingsResponse:
    """Update AI routing mode, model selection, chunking defaults, or cloud consent."""
    repo = ModelConfigRepository(db)
    cfg = repo.get_or_create_active()

    updates = payload.model_dump(exclude_unset=True)
    for text_field in ("local_llm_model", "cloud_llm_model"):
        if text_field in updates and updates[text_field] is not None:
            cleaned = updates[text_field].strip()
            if not cleaned:
                raise AppError(f"Field '{text_field}' cannot be empty.")
            updates[text_field] = cleaned

    next_mode = updates.get("ai_mode", cfg.ai_mode)
    next_consent = updates.get("cloud_consent_granted", cfg.cloud_consent_granted)
    next_chunk_size = updates.get("chunk_size_tokens", cfg.chunk_size_tokens)
    next_overlap = updates.get("chunk_overlap_tokens", cfg.chunk_overlap_tokens)

    if next_overlap >= next_chunk_size:
        raise AppError("chunk_overlap_tokens must be strictly less than chunk_size_tokens.")

    key_configured = bool(settings.OPENAI_API_KEY.strip())
    remote_configured = bool(
        settings.REMOTE_LLM_BASE_URL.strip() and settings.REMOTE_LLM_API_KEY.strip()
    )
    if next_mode == "cloud_only":
        if not next_consent:
            raise CloudConsentError(
                "Cannot switch to 'cloud_only' mode without granting explicit cloud consent."
            )
        if not key_configured:
            raise ProviderUnavailableError(
                "Cannot switch to 'cloud_only' mode because OPENAI_API_KEY is not configured."
            )
    elif next_mode == "server":
        if not next_consent:
            raise CloudConsentError(
                "Cannot switch to 'server' mode without granting explicit remote processing permission."
            )
        if not remote_configured and not key_configured:
            raise ProviderUnavailableError(
                "Cannot switch to 'server' mode because REMOTE_LLM_BASE_URL and REMOTE_LLM_API_KEY are not configured."
            )

    prev_consent = cfg.cloud_consent_granted
    cfg = repo.update(cfg, **updates)

    audit_repo = AuditLogRepository(db)
    audit_repo.record(
        action="settings.updated",
        resource_type="model_config",
        resource_id=str(cfg.id),
        details=updates,
    )
    if "cloud_consent_granted" in updates and updates["cloud_consent_granted"] != prev_consent:
        audit_repo.record(
            action="settings.cloud_consent_changed",
            resource_type="model_config",
            resource_id=str(cfg.id),
            details={"cloud_consent_granted": cfg.cloud_consent_granted},
        )

    return _serialize_settings(cfg, openai_key_configured=key_configured)


@router.get("/providers/health", response_model=ProvidersStatusResponse)
def get_providers_health(
    db: DbSession,
    _: LocalAuthToken,
    verify_openai_remote: bool = Query(default=False),
) -> ProvidersStatusResponse:
    """Return live availability for local Ollama (with model list) and OpenAI configuration."""
    cfg = ModelConfigRepository(db).get_or_create_active()
    return _collect_provider_status(cfg, verify_openai_remote=verify_openai_remote)
