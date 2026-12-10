"""Authenticated AI provider settings, consent management, Windows Credential Manager secrets, and health endpoints."""

from datetime import datetime, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, Query

from app.api.dependencies import AppSettings, DbSession, LocalAuthToken
from app.config import get_settings
from app.core.exceptions import (
    AppError,
    CloudConsentError,
    ModelUnavailableError,
    ProviderUnavailableError,
)
from app.core.provider_state import load_cloud_provider_state, update_cloud_provider_state
from app.core.secrets import (
    SecretStorageError,
    delete_provider_api_key,
    get_secret_storage_status,
    has_provider_api_key,
    save_provider_api_key,
)
from app.models.operations import ModelConfig
from app.repositories.operations import AuditLogRepository, ModelConfigRepository
from app.schemas.settings import (
    AISettingsResponse,
    AISettingsUpdateRequest,
    CloudConnectionTestResponse,
    CloudModelInfoSchema,
    CloudModelsListResponse,
    GroqApiKeySaveRequest,
    GroqApiKeyStatusResponse,
    LocalConnectionTestResponse,
    ProviderHealthResponse,
    ProvidersStatusResponse,
    SecretStorageStatusResponse,
)
from app.services.ai_providers.base import AIProviderAuthError, AIProviderError
from app.services.ai_providers.groq_provider import (
    GroqProvider,
    is_retired_groq_model,
    pick_recommended_groq_model,
)
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.openai_provider import OpenAIProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider

router = APIRouter(prefix="/settings", tags=["AI Settings"])


def _resolve_effective_groq_model(cfg: ModelConfig) -> str:
    settings = get_settings()
    candidate = (cfg.cloud_llm_model or "").strip()
    if not candidate or candidate.startswith("gpt-"):
        return settings.GROQ_MODEL
    return candidate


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

    state = load_cloud_provider_state()
    effective_groq_model = _resolve_effective_groq_model(cfg)
    groq = GroqProvider(
        base_url=state.groq_base_url,
        model_name=effective_groq_model,
        consent_granted=bool(cfg.cloud_consent_granted),
        enabled=state.groq_enabled,
        known_available_models=state.last_fetched_models,
    )
    groq_health = groq.health_check(verify_remote=False)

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
        groq=ProviderHealthResponse(
            provider_name=groq_health.provider_name,
            available=groq_health.available,
            model_name=groq_health.model_name,
            detail=groq_health.detail,
        ),
        remote_server=ProviderHealthResponse(
            provider_name=remote_health.provider_name,
            available=remote_health.available,
            model_name=remote_health.model_name,
            detail=remote_health.detail,
        ),
        ollama_models=ollama_models,
    )


def _safe_groq_key_status() -> tuple[bool, SecretStorageStatusResponse]:
    storage = get_secret_storage_status()
    storage_schema = SecretStorageStatusResponse(
        available=storage.available,
        backend_name=storage.backend_name,
        detail=storage.detail,
    )
    if not storage.available:
        return False, storage_schema
    try:
        return has_provider_api_key("groq"), storage_schema
    except SecretStorageError as exc:
        return False, SecretStorageStatusResponse(
            available=False,
            backend_name="unavailable",
            detail=exc.message,
        )


def _serialize_settings(
    cfg: ModelConfig,
    *,
    openai_key_configured: bool,
    verify_openai_remote: bool = False,
) -> AISettingsResponse:
    settings = get_settings()
    providers = _collect_provider_status(cfg, verify_openai_remote=verify_openai_remote)
    state = load_cloud_provider_state()
    groq_key_configured, storage_schema = _safe_groq_key_status()

    last_test = None
    if state.last_test_ok is not None or state.last_test_detail is not None:
        last_test = {
            "ok": state.last_test_ok,
            "detail": state.last_test_detail,
            "tested_at": state.last_test_at,
        }

    effective_groq_model = _resolve_effective_groq_model(cfg)
    available_groq_models = list(state.last_fetched_models or [])
    groq_model_retired = is_retired_groq_model(effective_groq_model)
    groq_model_available: bool | None
    if groq_model_retired:
        groq_model_available = False
    elif available_groq_models:
        groq_model_available = effective_groq_model in available_groq_models
    else:
        groq_model_available = None
    recommended_groq_model = pick_recommended_groq_model(available_groq_models)

    return AISettingsResponse(
        ai_mode=cfg.ai_mode,  # type: ignore[arg-type]
        cloud_provider=state.cloud_provider,  # type: ignore[arg-type]
        local_llm_model=cfg.local_llm_model,
        cloud_llm_model=cfg.cloud_llm_model,
        cloud_consent_granted=cfg.cloud_consent_granted,
        openai_key_configured=openai_key_configured,
        groq_base_url=state.groq_base_url,
        groq_model=effective_groq_model,
        groq_enabled=state.groq_enabled,
        groq_key_configured=groq_key_configured,
        groq_model_retired=groq_model_retired,
        groq_model_available=groq_model_available,
        recommended_groq_model=recommended_groq_model,
        available_groq_models=available_groq_models,
        secret_storage=storage_schema,
        last_cloud_test=last_test,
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
    """Update AI routing mode, provider, model selection, chunking defaults, or cloud consent."""
    repo = ModelConfigRepository(db)
    cfg = repo.get_or_create_active()

    updates = payload.model_dump(exclude_unset=True)
    for text_field in ("local_llm_model", "cloud_llm_model", "groq_model", "groq_base_url"):
        if text_field in updates and updates[text_field] is not None:
            cleaned = updates[text_field].strip()
            if not cleaned:
                raise AppError(f"Field '{text_field}' cannot be empty.")
            updates[text_field] = cleaned

    if "groq_base_url" in updates and updates["groq_base_url"] is not None:
        parsed = urlparse(updates["groq_base_url"])
        if parsed.scheme.lower() != "https" or not parsed.netloc:
            raise AppError("groq_base_url must be a valid HTTPS URL (e.g. https://api.groq.com/openai/v1).")
        updates["groq_base_url"] = updates["groq_base_url"].rstrip("/")

    # Persist non-secret Groq provider preferences outside SQL secrets
    state_updates: dict = {}
    for key in ("cloud_provider", "groq_base_url", "groq_enabled"):
        if key in updates:
            state_updates[key] = updates.pop(key)

    explicit_groq_model = updates.pop("groq_model", None)
    if explicit_groq_model is not None:
        updates["cloud_llm_model"] = explicit_groq_model

    current_state = load_cloud_provider_state()
    next_provider = state_updates.get("cloud_provider", current_state.cloud_provider)
    next_mode = updates.get("ai_mode", cfg.ai_mode)
    next_consent = updates.get("cloud_consent_granted", cfg.cloud_consent_granted)
    next_chunk_size = updates.get("chunk_size_tokens", cfg.chunk_size_tokens)
    next_overlap = updates.get("chunk_overlap_tokens", cfg.chunk_overlap_tokens)

    if next_overlap >= next_chunk_size:
        raise AppError("chunk_overlap_tokens must be strictly less than chunk_size_tokens.")

    key_configured = bool(settings.OPENAI_API_KEY.strip())
    groq_key_configured, _ = _safe_groq_key_status()

    if next_provider == "groq" and "cloud_llm_model" in updates:
        candidate_groq_model = str(updates["cloud_llm_model"])
        if is_retired_groq_model(candidate_groq_model):
            known_ids = list(current_state.last_fetched_models or [])
            rec = pick_recommended_groq_model(known_ids)
            hint = (
                f" Select '{rec}' or another active model returned by Groq."
                if rec
                else " Fetch available models first and select an active model."
            )
            raise ModelUnavailableError(
                f"Groq model '{candidate_groq_model}' is retired and cannot be selected.{hint}",
                details={
                    "model": candidate_groq_model,
                    "retired": True,
                    "recommended_model": rec,
                    "available_models": known_ids,
                },
            )
        if explicit_groq_model is not None and groq_key_configured:
            probe_url = state_updates.get("groq_base_url", current_state.groq_base_url)
            groq_probe = GroqProvider(
                base_url=probe_url,
                model_name=candidate_groq_model,
                consent_granted=bool(next_consent),
                enabled=bool(state_updates.get("groq_enabled", current_state.groq_enabled)),
            )
            verified_ids: list[str] = []
            verified_from_api = False
            try:
                try:
                    fetched = groq_probe.list_models(use_cache=True)
                except TypeError:
                    fetched = groq_probe.list_models()
                verified_ids = [m.id for m in fetched]
                verified_from_api = True
                update_cloud_provider_state(last_fetched_models=verified_ids)
            except AIProviderAuthError as exc:
                raise ProviderUnavailableError(str(exc)) from exc
            except AIProviderError:
                verified_ids = list(current_state.last_fetched_models or [])

            if verified_ids and candidate_groq_model not in verified_ids:
                rec = pick_recommended_groq_model(verified_ids)
                source_note = "authenticated Groq /models" if verified_from_api else "last fetched Groq models"
                raise ModelUnavailableError(
                    f"Groq model '{candidate_groq_model}' is not in {source_note}. "
                    + (
                        f"Recommended available model: '{rec}'."
                        if rec
                        else "Please fetch models and pick a supported model."
                    ),
                    details={
                        "model": candidate_groq_model,
                        "available_models": verified_ids,
                        "recommended_model": rec,
                    },
                )

    if (
        "groq_enabled" not in state_updates
        and next_provider == "groq"
        and next_consent
        and groq_key_configured
        and next_mode in ("cloud", "cloud_only")
    ):
        state_updates["groq_enabled"] = True
    if updates.get("cloud_consent_granted") is False and "groq_enabled" not in state_updates:
        state_updates["groq_enabled"] = False
    remote_configured = bool(
        settings.REMOTE_LLM_BASE_URL.strip() and settings.REMOTE_LLM_API_KEY.strip()
    )

    if next_mode in ("cloud", "cloud_only"):
        if not next_consent:
            raise CloudConsentError(
                f"Cannot switch to '{next_mode}' mode without granting explicit cloud consent."
            )
        if next_provider == "groq" and groq_key_configured:
            pass
        elif next_mode == "cloud_only" and key_configured:
            pass
        elif next_provider == "groq":
            raise ProviderUnavailableError(
                "Cannot switch to Cloud AI mode until a valid Groq API key is saved in Settings."
            )
        else:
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
    if updates:
        cfg = repo.update(cfg, **updates)
    if state_updates:
        update_cloud_provider_state(**state_updates)

    audit_details = {**updates, **state_updates}
    audit_repo = AuditLogRepository(db)
    audit_repo.record(
        action="settings.updated",
        resource_type="model_config",
        resource_id=str(cfg.id),
        details=audit_details,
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
    """Return live availability for local Ollama, Groq Cloud, OpenAI, and Remote Server."""
    cfg = ModelConfigRepository(db).get_or_create_active()
    return _collect_provider_status(cfg, verify_openai_remote=verify_openai_remote)


@router.put("/providers/groq/api-key", response_model=GroqApiKeyStatusResponse)
def save_groq_api_key(
    payload: GroqApiKeySaveRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> GroqApiKeyStatusResponse:
    """Save the Groq API key strictly inside Windows Credential Manager (never returns the key)."""
    save_provider_api_key("groq", payload.api_key)
    storage = get_secret_storage_status()
    cfg = ModelConfigRepository(db).get_or_create_active()
    AuditLogRepository(db).record(
        action="settings.groq_api_key_saved",
        resource_type="model_config",
        resource_id=str(cfg.id),
        details={"storage_backend": storage.backend_name},
    )
    return GroqApiKeyStatusResponse(
        configured=True,
        secret_storage=SecretStorageStatusResponse(
            available=storage.available,
            backend_name=storage.backend_name,
            detail=storage.detail,
        ),
        detail="Groq API key saved securely in OS Credential Manager.",
    )


@router.delete("/providers/groq/api-key", response_model=GroqApiKeyStatusResponse)
def remove_groq_api_key(
    db: DbSession,
    _: LocalAuthToken,
) -> GroqApiKeyStatusResponse:
    """Remove the Groq API key from Windows Credential Manager."""
    removed = delete_provider_api_key("groq")
    update_cloud_provider_state(
        groq_enabled=False,
        last_test_ok=None,
        last_test_detail=None,
        last_test_at=None,
    )
    storage = get_secret_storage_status()
    cfg = ModelConfigRepository(db).get_or_create_active()
    AuditLogRepository(db).record(
        action="settings.groq_api_key_removed",
        resource_type="model_config",
        resource_id=str(cfg.id),
        details={"removed": removed},
    )
    return GroqApiKeyStatusResponse(
        configured=False,
        secret_storage=SecretStorageStatusResponse(
            available=storage.available,
            backend_name=storage.backend_name,
            detail=storage.detail,
        ),
        detail="Groq API key removed from OS Credential Manager."
        if removed
        else "No Groq API key was stored.",
    )


@router.post("/providers/groq/test", response_model=CloudConnectionTestResponse)
def test_groq_connection(
    db: DbSession,
    _: LocalAuthToken,
) -> CloudConnectionTestResponse:
    """Probe Groq /models using stored credentials (does not expose key or alter consent)."""
    cfg = ModelConfigRepository(db).get_or_create_active()
    state = load_cloud_provider_state()
    groq = GroqProvider(
        base_url=state.groq_base_url,
        model_name=_resolve_effective_groq_model(cfg),
        consent_granted=bool(cfg.cloud_consent_granted),
        enabled=state.groq_enabled,
    )
    result = groq.test_connection()
    tested_at = datetime.now(timezone.utc).isoformat()
    model_ids = [m.id for m in (result.models or [])]
    update_cloud_provider_state(
        last_test_ok=result.ok,
        last_test_detail=result.detail,
        last_test_at=tested_at,
        **(
            {"last_fetched_models": model_ids}
            if model_ids
            else {}
        ),
    )
    AuditLogRepository(db).record(
        action="settings.groq_connection_tested",
        resource_type="model_config",
        resource_id=str(cfg.id),
        status="success" if result.ok else "failed",
        details={"ok": result.ok, "model_count": result.model_count},
    )
    return CloudConnectionTestResponse(
        provider="groq",
        ok=result.ok,
        detail=result.detail,
        model_count=result.model_count,
        configured_model_available=result.configured_model_available,
        tested_at=tested_at,
    )


@router.get("/providers/groq/models", response_model=CloudModelsListResponse)
def fetch_groq_models(
    db: DbSession,
    _: LocalAuthToken,
) -> CloudModelsListResponse:
    """Discover available Groq models from GET /models using the stored key."""
    cfg = ModelConfigRepository(db).get_or_create_active()
    state = load_cloud_provider_state()
    groq = GroqProvider(
        base_url=state.groq_base_url,
        model_name=_resolve_effective_groq_model(cfg),
        consent_granted=bool(cfg.cloud_consent_granted),
        enabled=state.groq_enabled,
    )
    try:
        models = groq.list_models()
    except AIProviderAuthError as exc:
        raise ProviderUnavailableError(str(exc)) from exc
    except AIProviderError as exc:
        raise ProviderUnavailableError(str(exc)) from exc

    update_cloud_provider_state(last_fetched_models=[m.id for m in models])
    return CloudModelsListResponse(
        provider="groq",
        models=[
            CloudModelInfoSchema(
                id=m.id,
                owned_by=m.owned_by,
                context_window=m.context_window,
            )
            for m in models
        ],
    )


@router.post("/providers/groq/reconcile", response_model=AISettingsResponse)
def reconcile_groq_model(
    db: DbSession,
    settings: AppSettings,
    _: LocalAuthToken,
) -> AISettingsResponse:
    """Detect retired or unavailable persisted Groq model IDs and reconcile against verified /models."""
    repo = ModelConfigRepository(db)
    cfg = repo.get_or_create_active()
    state = load_cloud_provider_state()
    current_model = _resolve_effective_groq_model(cfg)
    groq = GroqProvider(
        base_url=state.groq_base_url,
        model_name=current_model,
        consent_granted=bool(cfg.cloud_consent_granted),
        enabled=state.groq_enabled,
    )
    try:
        models = groq.list_models(use_cache=False)
    except (AIProviderAuthError, AIProviderError) as exc:
        raise ProviderUnavailableError(str(exc)) from exc

    verified_ids = [m.id for m in models]
    tested_at = datetime.now(timezone.utc).isoformat()
    needs_change = is_retired_groq_model(current_model) or current_model not in verified_ids
    selected_model = current_model

    if needs_change:
        replacement = pick_recommended_groq_model(verified_ids)
        if not replacement:
            raise ModelUnavailableError(
                "No chat-capable Groq model was returned by authenticated /models.",
                details={"model": current_model, "available_models": verified_ids},
            )
        selected_model = replacement
        cfg = repo.update(cfg, cloud_llm_model=replacement)
        AuditLogRepository(db).record(
            action="settings.groq_model_reconciled",
            resource_type="model_config",
            resource_id=str(cfg.id),
            details={
                "old_model": current_model,
                "new_model": replacement,
                "retired": is_retired_groq_model(current_model),
            },
        )
        detail = (
            f"Connected to Groq ({len(models)} models available; reconciled '{current_model}' -> "
            f"'{replacement}' and verified)."
        )
    else:
        detail = (
            f"Connected to Groq ({len(models)} models available; selected '{current_model}' verified)."
        )

    update_cloud_provider_state(
        last_test_ok=True,
        last_test_detail=detail,
        last_test_at=tested_at,
        last_fetched_models=verified_ids,
    )
    return _serialize_settings(
        cfg,
        openai_key_configured=bool(settings.OPENAI_API_KEY.strip()),
    )


@router.post("/providers/ollama/test", response_model=LocalConnectionTestResponse)
def test_ollama_connection(
    db: DbSession,
    _: LocalAuthToken,
) -> LocalConnectionTestResponse:
    """Test local Ollama connectivity and return installed local model inventory."""
    cfg = ModelConfigRepository(db).get_or_create_active()
    ollama = OllamaProvider(model_name=cfg.local_llm_model)
    health = ollama.health_check()
    try:
        installed = ollama.list_local_models()
    except Exception:
        installed = []
    return LocalConnectionTestResponse(
        ok=health.available,
        model_name=health.model_name,
        detail=health.detail,
        installed_models=installed,
    )
