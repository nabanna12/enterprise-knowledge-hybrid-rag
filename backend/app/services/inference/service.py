"""Unified RAG + Dual-Mode LLM inference service (Local Ollama + Remote FastAPI Server)."""

from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
import logging
import threading
import time
from typing import Any, Literal
import uuid

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import (
    AppError,
    CloudConsentError,
    ModelUnavailableError,
    ProviderUnavailableError,
    ResourceNotFoundError,
)
from app.core.provider_state import load_cloud_provider_state
from app.repositories.chat import ConversationRepository
from app.repositories.operations import AuditLogRepository, ModelConfigRepository
from app.services.ai_providers.base import (
    AIProviderAuthError,
    AIProviderError,
    AIProviderModelError,
    AIProviderTimeoutError,
    BaseAIProvider,
    ChatMessageInput,
    GenerationResult,
    StreamChunk,
)
from app.services.ai_providers.groq_provider import GroqProvider, is_retired_groq_model
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider
from app.services.inference.capabilities import CapabilityDetectionService
from app.services.inference.reliability import (
    get_default_circuit_breaker,
    get_default_idempotency_store,
)
from app.services.inference.telemetry import get_default_telemetry
from app.services.rag.grounding import assess_evidence_sufficiency
from app.services.rag.prompts import build_rag_messages
from app.services.retrieval.hybrid import hybrid_search
from app.services.retrieval.models import RetrievalFilters, RetrievedChunk

logger = logging.getLogger(__name__)

CanonicalMode = Literal["local", "cloud", "server", "auto"]
SUPPORTED_MODES = {"local", "local_only", "cloud", "cloud_only", "server", "auto", "hybrid"}

INSUFFICIENT_EVIDENCE_ANSWER = (
    "There is insufficient supporting evidence in your indexed documents to answer that question reliably. "
    "Try rephrasing your question, removing restrictive filters, or ingesting additional documents."
)


class InferenceRateLimitError(AppError):
    """Raised when inference calls exceed the configured per-minute limit."""

    status_code = 429
    code = "rate_limit_exceeded"


class InferenceValidationError(AppError):
    """Raised when inference request parameters fail safety or size validation."""

    status_code = 422
    code = "validation_error"


def normalize_inference_mode(mode: str | None) -> CanonicalMode:
    """Map canonical and legacy AI mode labels onto local | cloud | server | auto."""
    raw = (mode or "auto").strip().lower()
    if raw in ("local", "local_only"):
        return "local"
    if raw in ("cloud", "cloud_only"):
        return "cloud"
    if raw == "server":
        return "server"
    if raw in ("auto", "hybrid"):
        return "auto"
    raise InferenceValidationError(
        f"Unsupported inference mode '{mode}'. Expected 'local', 'cloud', 'server', or 'auto'."
    )


class InferenceRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter (60s window)."""

    def __init__(self, max_per_minute: int | None = None) -> None:
        settings = get_settings()
        self._max_per_minute = (
            settings.INFERENCE_RATE_LIMIT_PER_MINUTE
            if max_per_minute is None
            else max_per_minute
        )
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check_and_consume(self, key: str = "default") -> None:
        """Consume one request token or raise HTTP 429 AppError if rate limit exceeded."""
        if self._max_per_minute <= 0:
            return
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            bucket = self._events.setdefault(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_per_minute:
                raise InferenceRateLimitError(
                    "Inference rate limit exceeded. Please wait briefly before retrying."
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


_DEFAULT_RATE_LIMITER = InferenceRateLimiter()


def get_default_rate_limiter() -> InferenceRateLimiter:
    """Return process-wide rate limiter instance."""
    return _DEFAULT_RATE_LIMITER


@dataclass(slots=True)
class UnifiedInferenceRequest:
    """Validated input for single-shot or streaming dual-mode RAG inference."""

    query: str
    mode: str | None = None
    stream: bool = False
    allow_remote: bool | None = None
    allow_local_fallback: bool = False
    conversation_id: uuid.UUID | None = None
    retrieval_mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"
    top_k: int = 5
    candidate_k: int = 20
    use_reranker: bool = True
    temperature: float = 0.1
    max_tokens: int = 768
    filters: RetrievalFilters | None = None
    request_id: str | None = None
    rate_limit_key: str = "default"


@dataclass(slots=True)
class InferenceCitation:
    """Serializable citation snapshot built from a retrieved chunk."""

    id: uuid.UUID | None
    reference_number: int
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    file_name_snapshot: str
    file_path_snapshot: str
    page_number: int | None
    relevance_score: float
    excerpt: str


@dataclass(slots=True)
class UnifiedInferenceResult:
    """Complete result for a single-shot or finalized streaming inference run."""

    request_id: str
    status: Literal["success", "interrupted", "failed"]
    mode: CanonicalMode
    provider: Literal["local", "cloud", "server", "none"]
    provider_name: str | None
    provider_label: str
    model: str | None
    answer: str
    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    insufficient_evidence: bool
    grounding_reason: str
    route_reason: str
    fallback_used: bool
    fallback_notice: str | None
    retrieval_ms: int
    rerank_ms: int
    load_duration_ms: int
    first_token_ms: int
    generation_time_ms: int
    total_time_ms: int
    token_usage: dict[str, int] = field(default_factory=dict)
    tokens_per_second: float = 0.0
    citations: list[InferenceCitation] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None


@dataclass(slots=True)
class InferenceStreamEvent:
    """Structured Server-Sent Event payload yielded during streaming inference."""

    event: Literal["meta", "token", "citations", "done", "interrupted", "error"]
    data: dict[str, Any]


def _citation_dicts_from_hits(hits: list[RetrievedChunk]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for idx, hit in enumerate(hits, start=1):
        rows.append(
            {
                "document_id": hit.document_id,
                "chunk_id": hit.chunk_id,
                "file_name_snapshot": hit.file_name,
                "file_path_snapshot": hit.file_path,
                "page_number": hit.page_number,
                "relevance_score": round(float(hit.final_score), 6),
                "excerpt": hit.excerpt(320),
            }
        )
    return rows


def _public_provider_label(provider_name: str | None) -> Literal["local", "cloud", "server", "none"]:
    if provider_name in ("ollama", "local"):
        return "local"
    if provider_name in ("groq", "openai", "cloud"):
        return "cloud"
    if provider_name in ("server", "remote"):
        return "server"
    return "none"


def _human_provider_label(provider_name: str | None) -> str:
    if provider_name in ("ollama", "local"):
        return "Local AI"
    if provider_name == "groq":
        return "Groq Cloud AI"
    if provider_name in ("openai", "cloud"):
        return "Cloud AI"
    if provider_name in ("server", "remote"):
        return "Remote Server AI"
    return "Grounding Guard"


_UNSET = object()


class UnifiedInferenceService:
    """Orchestrates retrieval, privacy-aware provider selection, and single-shot/streaming LLM inference."""

    def __init__(
        self,
        *,
        ollama_provider: OllamaProvider | None = None,
        remote_provider: RemoteFastAPIProvider | None = None,
        groq_provider: GroqProvider | None = None,
        embedder: Any | None = None,
        reranker: Any | None = None,
        rate_limiter: InferenceRateLimiter | None = None,
        circuit_breaker: Any = _UNSET,
        capability_service: Any = _UNSET,
        telemetry_recorder: Any = _UNSET,
        idempotency_store: Any = _UNSET,
    ) -> None:
        self._ollama_override = ollama_provider
        self._remote_override = remote_provider
        self._groq_override = groq_provider
        self._embedder = embedder
        self._reranker = reranker
        self._rate_limiter = rate_limiter or get_default_rate_limiter()
        self._circuit_breaker = (
            get_default_circuit_breaker() if circuit_breaker is _UNSET else circuit_breaker
        )
        self._capability_service = (
            CapabilityDetectionService() if capability_service is _UNSET else capability_service
        )
        self._telemetry = (
            get_default_telemetry() if telemetry_recorder is _UNSET else telemetry_recorder
        )
        self._idempotency = (
            get_default_idempotency_store() if idempotency_store is _UNSET else idempotency_store
        )

    def _validate_request(self, req: UnifiedInferenceRequest) -> tuple[str, CanonicalMode]:
        settings = get_settings()
        query = req.query.strip()
        if not query:
            raise InferenceValidationError("Query must not be empty.")
        if len(query) > settings.INFERENCE_MAX_QUERY_CHARS:
            raise InferenceValidationError(
                f"Query exceeds maximum length ({settings.INFERENCE_MAX_QUERY_CHARS} characters)."
            )
        if req.top_k < 1 or req.top_k > 20:
            raise InferenceValidationError("top_k must be between 1 and 20.")
        if req.max_tokens < 32 or req.max_tokens > 4096:
            raise InferenceValidationError("max_tokens must be between 32 and 4096.")
        if req.temperature < 0.0 or req.temperature > 1.5:
            raise InferenceValidationError("temperature must be between 0.0 and 1.5.")
        mode = normalize_inference_mode(req.mode)
        return query, mode

    def _build_providers(
        self,
        *,
        db: Session,
        mode: CanonicalMode | None = None,
        allow_remote_override: bool | None,
    ) -> tuple[OllamaProvider, BaseAIProvider, bool, CanonicalMode]:
        settings = get_settings()
        cfg_repo = ModelConfigRepository(db)
        active_cfg = cfg_repo.get_active()

        configured_mode = normalize_inference_mode(
            active_cfg.ai_mode if active_cfg is not None else settings.AI_MODE
        )
        local_model = (
            active_cfg.local_llm_model if active_cfg is not None else settings.OLLAMA_MODEL
        )
        persistent_consent = (
            bool(active_cfg.cloud_consent_granted)
            if active_cfg is not None
            else bool(settings.REMOTE_LLM_CONSENT_GRANTED or settings.OPENAI_CONSENT_GRANTED)
        )
        # Security invariant: per-request allow_remote=true must NEVER bypass persisted consent.
        if allow_remote_override is True and not persistent_consent:
            raise CloudConsentError(
                "Cloud/remote inference is blocked until explicit user consent is enabled in Settings."
            )
        remote_permitted = False if allow_remote_override is False else persistent_consent

        ollama = self._ollama_override or OllamaProvider(model_name=local_model)

        runtime_state = load_cloud_provider_state()
        external: BaseAIProvider
        if self._groq_override is not None:
            external = self._groq_override
            external.consent_granted = remote_permitted  # type: ignore[attr-defined]
        elif self._remote_override is not None:
            external = self._remote_override
            if hasattr(external, "consent_granted"):
                external.consent_granted = remote_permitted  # type: ignore[attr-defined]
        elif mode == "server" or (
            runtime_state.cloud_provider == "remote" and settings.REMOTE_LLM_BASE_URL.strip()
        ):
            external = RemoteFastAPIProvider(consent_granted=remote_permitted)
        else:
            raw_cloud_model = (
                active_cfg.cloud_llm_model if active_cfg is not None else settings.GROQ_MODEL
            )
            groq_model = (
                settings.GROQ_MODEL
                if not raw_cloud_model or raw_cloud_model.startswith("gpt-")
                else raw_cloud_model
            )
            external = GroqProvider(
                base_url=runtime_state.groq_base_url,
                model_name=groq_model,
                consent_granted=remote_permitted,
                enabled=runtime_state.groq_enabled,
                validate_model_before_chat=True,
                known_available_models=runtime_state.last_fetched_models,
                persist_state_on_refresh=True,
            )

        return ollama, external, remote_permitted, configured_mode

    def _resolve_plan(
        self,
        *,
        mode: CanonicalMode,
        remote_permitted: bool,
        allow_local_fallback: bool,
        ollama: OllamaProvider,
        remote: BaseAIProvider,
    ) -> tuple[list[tuple[BaseAIProvider, str]], str | None]:
        """Determine ordered candidate providers respecting privacy and local capability."""
        ext_key = _public_provider_label(remote.provider_name)
        ext_label = _human_provider_label(remote.provider_name)

        if mode == "local":
            if not self._is_circuit_open("local"):
                ollama_health = ollama.health_check()
                if not ollama_health.available:
                    raise ProviderUnavailableError(
                        f"Local Ollama unavailable: {ollama_health.detail} "
                        "Start Ollama or switch AI mode to Automatic/Cloud if consent is enabled."
                    )
            else:
                raise ProviderUnavailableError(
                    "Local Ollama circuit breaker is temporarily open due to repeated failures. "
                    "Switch to Cloud mode if consent is enabled, or retry shortly."
                )
            return [(ollama, "local_mode_selected")], None

        if mode in ("cloud", "server"):
            if not remote_permitted:
                raise CloudConsentError(
                    f"{ext_label} requires explicit user cloud consent to be enabled in Settings."
                )
            if self._is_circuit_open(ext_key):
                if allow_local_fallback and not self._is_circuit_open("local"):
                    local_health = ollama.health_check()
                    if local_health.available:
                        return [(ollama, f"{ext_key}_circuit_open_local_fallback")], (
                            f"{ext_label} temporarily paused by circuit breaker; switched to Local AI (Ollama)."
                        )
                raise ProviderUnavailableError(
                    f"{ext_label} circuit breaker is temporarily open."
                )
            remote_health = (
                remote.health_check(verify_remote=True)
                if hasattr(remote, "health_check")
                else None
            )
            if remote_health and remote_health.available:
                candidates: list[tuple[BaseAIProvider, str]] = [(remote, f"{ext_key}_mode_active")]
                if allow_local_fallback and not self._is_circuit_open("local"):
                    if ollama.health_check().available:
                        candidates.append((ollama, f"{ext_key}_failed_local_fallback"))
                return candidates, None
            detail = remote_health.detail if remote_health else "Cloud provider unavailable."
            if allow_local_fallback and not self._is_circuit_open("local"):
                if ollama.health_check().available:
                    return [(ollama, f"{ext_key}_unavailable_local_fallback")], (
                        f"{ext_label} unavailable ({detail}); using Local AI (Ollama) instead."
                    )
            if "consent" in detail.lower() or "not configured" in detail.lower() or "disabled" in detail.lower():
                raise CloudConsentError(detail)
            if (
                is_retired_groq_model(getattr(remote, "model_name", None))
                or "retired" in detail.lower()
                or "not accessible" in detail.lower()
                or "not listed" in detail.lower()
            ):
                raise ModelUnavailableError(
                    detail,
                    details={
                        "model": getattr(remote, "model_name", None),
                        "retired": is_retired_groq_model(getattr(remote, "model_name", None)),
                    },
                )
            raise ProviderUnavailableError(f"{ext_label} unavailable: {detail}")

        # AUTO MODE: Privacy -> Local capability & health -> Cloud/Server only if permitted
        local_open = self._is_circuit_open("local")
        local_health = (
            ollama.health_check()
            if not local_open
            else type("H", (), {"available": False, "detail": "Circuit breaker open."})()
        )
        local_suitable, suitability_reason = self._check_local_suitability(ollama)

        ordered: list[tuple[BaseAIProvider, str]] = []
        if local_health.available and local_suitable:
            ordered.append((ollama, "auto_local_healthy"))
            if remote_permitted and not self._is_circuit_open(ext_key):
                remote_health = remote.health_check(verify_remote=False)
                if remote_health.available:
                    ordered.append((remote, f"auto_local_runtime_fallback_to_{ext_key}"))
            return ordered, None

        # Local unavailable, unsuitable, or circuit-open
        reason = local_health.detail if not local_health.available else suitability_reason
        if not remote_permitted:
            raise ProviderUnavailableError(
                f"Local Ollama cannot handle this request ({reason}), and cloud/remote inference is "
                "disabled by your privacy settings. Enable Cloud Consent in Settings or start Local Ollama."
            )

        if self._is_circuit_open(ext_key):
            if local_health.available:
                return [(ollama, f"auto_{ext_key}_circuit_open_using_local")], (
                    f"{ext_label} temporarily paused; attempting Local AI (Ollama)."
                )
            raise ProviderUnavailableError(
                f"Local Ollama unavailable ({reason}) and {ext_label} circuit breaker is open."
            )

        remote_health = remote.health_check(verify_remote=True)
        if remote_health.available:
            ordered.append((remote, f"auto_fallback_to_{ext_key}"))
            return ordered, (
                f"Local Ollama unavailable or unsuitable ({reason}); switched automatically to {ext_label}."
            )

        raise ProviderUnavailableError(
            f"Both local and remote/cloud AI providers are unavailable. "
            f"Local: {reason} {ext_label}: {remote_health.detail}"
        )

    def _check_local_suitability(self, ollama: OllamaProvider) -> tuple[bool, str]:
        if self._capability_service is None:
            return True, "capability_assumed_suitable"
        try:
            report = self._capability_service.assess(ollama_provider=ollama)
            return bool(report.local_suitable), str(report.suitability_reason)
        except Exception as exc:
            logger.warning("Capability suitability check failed: %s", exc)
            return True, "capability_check_fallback"

    def _is_circuit_open(self, provider_key: str) -> bool:
        if self._circuit_breaker is None:
            return False
        return bool(self._circuit_breaker.is_open(provider_key))

    def _record_cb_success(self, provider_key: str) -> None:
        if self._circuit_breaker is not None:
            self._circuit_breaker.record_success(provider_key)

    def _record_cb_failure(self, provider_key: str) -> None:
        if self._circuit_breaker is not None:
            self._circuit_breaker.record_failure(provider_key)

    def _record_telemetry(self, **kwargs: Any) -> None:
        if self._telemetry is not None:
            try:
                self._telemetry.record(**kwargs)
            except Exception as exc:
                logger.warning("Telemetry recording error: %s", exc)

    def _prepare_rag_context(
        self,
        db: Session,
        req: UnifiedInferenceRequest,
        query: str,
    ) -> tuple[
        Any,  # conversation
        Any,  # user_msg
        Any,  # retrieval
        Any,  # assessment
        list[ChatMessageInput],
        list[RetrievedChunk],
        list[dict[str, Any]],
    ]:
        conv_repo = ConversationRepository(db)
        user = conv_repo.get_default_user()
        if req.conversation_id is not None:
            conversation = conv_repo.get_by_id(req.conversation_id)
            if conversation is None:
                raise ResourceNotFoundError("Conversation not found.")
        else:
            title = query[:77].rstrip() + ("..." if len(query) > 80 else "")
            conversation = conv_repo.create_conversation(user_id=user.id, title=title)

        history_rows = conv_repo.list_recent_messages(conversation.id, limit=6)
        history = [
            ChatMessageInput(role=m.role, content=m.content)  # type: ignore[arg-type]
            for m in history_rows
            if m.role in ("user", "assistant")
        ]

        user_msg = conv_repo.add_message(
            conversation_id=conversation.id,
            role="user",
            content=query,
        )

        retrieval = hybrid_search(
            db,
            query,
            mode=req.retrieval_mode,
            top_k=req.top_k,
            candidate_k=req.candidate_k,
            use_reranker=req.use_reranker,
            filters=req.filters,
            embedder=self._embedder,
            reranker=self._reranker,
        )
        assessment = assess_evidence_sufficiency(retrieval)
        supporting_hits = assessment.supporting_hits
        citation_dicts = _citation_dicts_from_hits(supporting_hits)

        if assessment.sufficient:
            built_prompt = build_rag_messages(
                query=query,
                hits=supporting_hits,
                history=history,
            )
            messages = built_prompt.messages
            included_hits = built_prompt.included_hits
            citation_dicts = _citation_dicts_from_hits(included_hits)
        else:
            messages = []
            included_hits = []

        return conversation, user_msg, retrieval, assessment, messages, included_hits, citation_dicts

    def _persist_assistant_and_audit(
        self,
        *,
        db: Session,
        conversation_id: uuid.UUID,
        answer: str,
        provider_name: str | None,
        model_name: str | None,
        token_usage: dict[str, Any],
        latency_ms: int,
        citation_dicts: list[dict[str, Any]],
        request_id: str,
        mode: CanonicalMode,
        route_reason: str,
        fallback_used: bool,
        status: str,
        retrieval_ms: int,
        rerank_ms: int,
    ) -> tuple[Any, list[InferenceCitation]]:
        conv_repo = ConversationRepository(db)
        assistant_msg = conv_repo.add_message(
            conversation_id=conversation_id,
            role="assistant",
            content=answer,
            provider_name=provider_name,
            model_name=model_name,
            token_usage=token_usage,
            latency_ms=latency_ms,
        )
        saved_citations = []
        if citation_dicts:
            saved_citations = conv_repo.add_citations(
                message_id=assistant_msg.id,
                citations=citation_dicts,
            )
        db.commit()

        # Non-sensitive operational audit entry only (no query, prompt, or chunk text)
        AuditLogRepository(db).record(
            action="inference.generate",
            resource_type="conversation",
            resource_id=str(conversation_id),
            status=status,
            details={
                "request_id": request_id,
                "mode": mode,
                "provider": _public_provider_label(provider_name),
                "model": model_name,
                "route_reason": route_reason,
                "fallback_used": fallback_used,
                "retrieval_ms": retrieval_ms,
                "rerank_ms": rerank_ms,
                "generation_time_ms": latency_ms,
                "citation_count": len(citation_dicts),
            },
        )
        db.commit()

        citations_out: list[InferenceCitation] = []
        for idx, cdict in enumerate(citation_dicts):
            saved = saved_citations[idx] if idx < len(saved_citations) else None
            citations_out.append(
                InferenceCitation(
                    id=saved.id if saved is not None else None,
                    reference_number=idx + 1,
                    document_id=cdict["document_id"],
                    chunk_id=cdict["chunk_id"],
                    file_name_snapshot=cdict["file_name_snapshot"],
                    file_path_snapshot=cdict["file_path_snapshot"],
                    page_number=cdict.get("page_number"),
                    relevance_score=float(cdict["relevance_score"]),
                    excerpt=cdict["excerpt"],
                )
            )
        return assistant_msg, citations_out

    def generate(
        self,
        db: Session,
        req: UnifiedInferenceRequest,
    ) -> UnifiedInferenceResult:
        """Execute validated single-shot dual-mode RAG inference."""
        if req.request_id and self._idempotency is not None:
            cached = self._idempotency.get(req.request_id)
            if cached is not None:
                return cached
        t_start = time.perf_counter()
        request_id = req.request_id or str(uuid.uuid4())
        self._rate_limiter.check_and_consume(req.rate_limit_key)
        query, explicit_mode = self._validate_request(req)

        requested_mode = normalize_inference_mode(req.mode) if req.mode else None
        ollama, remote, remote_permitted, default_mode = self._build_providers(
            db=db,
            mode=requested_mode,
            allow_remote_override=req.allow_remote,
        )
        mode: CanonicalMode = requested_mode or default_mode

        (
            conversation,
            user_msg,
            retrieval,
            assessment,
            messages,
            _included_hits,
            citation_dicts,
        ) = self._prepare_rag_context(db, req, query)

        if not assessment.sufficient:
            total_ms = int(round((time.perf_counter() - t_start) * 1000))
            assistant_msg, citations_out = self._persist_assistant_and_audit(
                db=db,
                conversation_id=conversation.id,
                answer=INSUFFICIENT_EVIDENCE_ANSWER,
                provider_name=None,
                model_name=None,
                token_usage={},
                latency_ms=total_ms,
                citation_dicts=citation_dicts,
                request_id=request_id,
                mode=mode,
                route_reason="insufficient_evidence",
                fallback_used=False,
                status="success",
                retrieval_ms=retrieval.retrieval_ms,
                rerank_ms=retrieval.rerank_ms,
            )
            self._record_telemetry(
                mode=mode,
                provider="none",
                model=None,
                retrieval_ms=retrieval.retrieval_ms,
                rerank_ms=retrieval.rerank_ms,
                generation_ms=0,
                fallback_used=False,
                timed_out=False,
                failed=False,
            )
            return UnifiedInferenceResult(
                request_id=request_id,
                status="success",
                mode=mode,
                provider="none",
                provider_name="grounding_guard",
                provider_label="Grounding Guard",
                model=None,
                answer=INSUFFICIENT_EVIDENCE_ANSWER,
                conversation_id=conversation.id,
                user_message_id=user_msg.id,
                assistant_message_id=assistant_msg.id,
                insufficient_evidence=True,
                grounding_reason=assessment.reason,
                route_reason="insufficient_evidence",
                fallback_used=False,
                fallback_notice=None,
                retrieval_ms=retrieval.retrieval_ms,
                rerank_ms=retrieval.rerank_ms,
                load_duration_ms=0,
                first_token_ms=0,
                generation_time_ms=0,
                total_time_ms=total_ms,
                citations=citations_out,
            )

        candidates, initial_notice = self._resolve_plan(
            mode=mode,
            remote_permitted=remote_permitted,
            allow_local_fallback=req.allow_local_fallback,
            ollama=ollama,
            remote=remote,
        )

        gen_result: GenerationResult | None = None
        chosen_route = candidates[0][1]
        fallback_used = initial_notice is not None
        fallback_notice = initial_notice
        last_error: Exception | None = None

        for idx, (provider, route_reason) in enumerate(candidates):
            provider_key = _public_provider_label(provider.provider_name)
            try:
                gen_result = self._execute_with_retry(
                    provider=provider,
                    messages=messages,
                    temperature=req.temperature,
                    max_tokens=req.max_tokens,
                )
                chosen_route = route_reason
                if idx > 0:
                    fallback_used = True
                    fallback_notice = (
                        f"Primary provider failed; completed using {provider_key} provider."
                    )
                self._record_cb_success(provider_key)
                break
            except (AIProviderAuthError, AIProviderModelError) as exc:
                self._record_cb_failure(provider_key)
                last_error = exc
                if mode in ("cloud", "server"):
                    if isinstance(exc, AIProviderModelError):
                        raise ModelUnavailableError(
                            str(exc),
                            details={
                                "model": exc.model_name,
                                "available_models": exc.available_models,
                                "retired": exc.retired,
                            },
                        ) from exc
                    raise CloudConsentError(str(exc)) from exc
            except Exception as exc:
                self._record_cb_failure(provider_key)
                last_error = exc
                logger.warning("Provider '%s' failed during generation: %s", provider_key, exc)

        if gen_result is None:
            self._record_telemetry(
                mode=mode,
                provider="none",
                model=None,
                retrieval_ms=retrieval.retrieval_ms,
                rerank_ms=retrieval.rerank_ms,
                generation_ms=0,
                fallback_used=fallback_used,
                timed_out=isinstance(last_error, AIProviderTimeoutError),
                failed=True,
            )
            if isinstance(last_error, AIProviderModelError):
                raise ModelUnavailableError(
                    str(last_error),
                    details={
                        "model": last_error.model_name,
                        "available_models": last_error.available_models,
                        "retired": last_error.retired,
                    },
                ) from last_error
            raise ProviderUnavailableError(
                f"Inference failed across all permitted providers: {last_error}"
            ) from last_error

        total_ms = int(round((time.perf_counter() - t_start) * 1000))
        pub_provider = _public_provider_label(gen_result.provider_name)
        assistant_msg, citations_out = self._persist_assistant_and_audit(
            db=db,
            conversation_id=conversation.id,
            answer=gen_result.content,
            provider_name=gen_result.provider_name,
            model_name=gen_result.model_name,
            token_usage=gen_result.token_usage,
            latency_ms=gen_result.latency_ms,
            citation_dicts=citation_dicts,
            request_id=request_id,
            mode=mode,
            route_reason=chosen_route,
            fallback_used=fallback_used,
            status="success",
            retrieval_ms=retrieval.retrieval_ms,
            rerank_ms=retrieval.rerank_ms,
        )
        completion_tokens = int(gen_result.token_usage.get("completion_tokens", 0))
        self._record_telemetry(
            mode=mode,
            provider=pub_provider,
            model=gen_result.model_name,
            load_duration_ms=gen_result.load_duration_ms,
            retrieval_ms=retrieval.retrieval_ms,
            rerank_ms=retrieval.rerank_ms,
            first_token_ms=gen_result.first_token_ms or gen_result.latency_ms,
            generation_ms=gen_result.latency_ms,
            token_count=completion_tokens,
            tokens_per_second=gen_result.tokens_per_second,
            fallback_used=fallback_used,
            timed_out=False,
            failed=False,
        )
        result = UnifiedInferenceResult(
            request_id=request_id,
            status="success",
            mode=mode,
            provider=pub_provider,
            provider_name=gen_result.provider_name,
            provider_label=_human_provider_label(gen_result.provider_name),
            model=gen_result.model_name,
            answer=gen_result.content,
            conversation_id=conversation.id,
            user_message_id=user_msg.id,
            assistant_message_id=assistant_msg.id,
            insufficient_evidence=False,
            grounding_reason=assessment.reason,
            route_reason=chosen_route,
            fallback_used=fallback_used,
            fallback_notice=fallback_notice,
            retrieval_ms=retrieval.retrieval_ms,
            rerank_ms=retrieval.rerank_ms,
            load_duration_ms=gen_result.load_duration_ms,
            first_token_ms=gen_result.first_token_ms or gen_result.latency_ms,
            generation_time_ms=gen_result.latency_ms,
            total_time_ms=total_ms,
            token_usage=gen_result.token_usage,
            tokens_per_second=gen_result.tokens_per_second,
            citations=citations_out,
        )
        if req.request_id and self._idempotency is not None:
            self._idempotency.put(req.request_id, result)
        return result

    def _execute_with_retry(
        self,
        *,
        provider: BaseAIProvider,
        messages: list[ChatMessageInput],
        temperature: float,
        max_tokens: int,
    ) -> GenerationResult:
        settings = get_settings()
        max_retries = max(0, settings.LLM_MAX_RETRIES)
        backoff = max(0.0, settings.LLM_RETRY_BACKOFF_SECONDS)
        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                return provider.generate(
                    messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            except (AIProviderAuthError, AIProviderModelError):
                raise
            except (AIProviderTimeoutError, AIProviderError) as exc:
                last_exc = exc
                if attempt >= max_retries:
                    break
                time.sleep(backoff * (2**attempt))
        assert last_exc is not None
        raise last_exc

    def generate_stream(
        self,
        db: Session,
        req: UnifiedInferenceRequest,
        *,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> Iterator[InferenceStreamEvent]:
        """Stream RAG tokens as SSE events with strict pre-first-token-only fallback."""
        t_start = time.perf_counter()
        request_id = req.request_id or str(uuid.uuid4())
        self._rate_limiter.check_and_consume(req.rate_limit_key)
        query, _ = self._validate_request(req)

        requested_mode = normalize_inference_mode(req.mode) if req.mode else None
        ollama, remote, remote_permitted, default_mode = self._build_providers(
            db=db,
            mode=requested_mode,
            allow_remote_override=req.allow_remote,
        )
        mode: CanonicalMode = requested_mode or default_mode

        (
            conversation,
            user_msg,
            retrieval,
            assessment,
            messages,
            _included_hits,
            citation_dicts,
        ) = self._prepare_rag_context(db, req, query)

        if not assessment.sufficient:
            total_ms = int(round((time.perf_counter() - t_start) * 1000))
            assistant_msg, citations_out = self._persist_assistant_and_audit(
                db=db,
                conversation_id=conversation.id,
                answer=INSUFFICIENT_EVIDENCE_ANSWER,
                provider_name=None,
                model_name=None,
                token_usage={},
                latency_ms=total_ms,
                citation_dicts=citation_dicts,
                request_id=request_id,
                mode=mode,
                route_reason="insufficient_evidence",
                fallback_used=False,
                status="success",
                retrieval_ms=retrieval.retrieval_ms,
                rerank_ms=retrieval.rerank_ms,
            )
            yield InferenceStreamEvent(
                event="meta",
                data={
                    "request_id": request_id,
                    "mode": mode,
                    "provider": "none",
                    "provider_name": "grounding_guard",
                    "provider_label": "Grounding Guard",
                    "model": None,
                    "conversation_id": str(conversation.id),
                    "insufficient_evidence": True,
                    "grounding_reason": assessment.reason,
                    "retrieval_ms": retrieval.retrieval_ms,
                    "rerank_ms": retrieval.rerank_ms,
                    "fallback_used": False,
                    "fallback_notice": None,
                },
            )
            yield InferenceStreamEvent(event="token", data={"text": INSUFFICIENT_EVIDENCE_ANSWER})
            yield InferenceStreamEvent(
                event="citations",
                data={"citations": [self._serialize_citation(c) for c in citations_out]},
            )
            yield InferenceStreamEvent(
                event="done",
                data={
                    "status": "success",
                    "request_id": request_id,
                    "provider": "none",
                    "provider_name": "grounding_guard",
                    "provider_label": "Grounding Guard",
                    "model": None,
                    "conversation_id": str(conversation.id),
                    "user_message_id": str(user_msg.id),
                    "assistant_message_id": str(assistant_msg.id),
                    "generation_time_ms": 0,
                    "total_time_ms": total_ms,
                },
            )
            return

        candidates, initial_notice = self._resolve_plan(
            mode=mode,
            remote_permitted=remote_permitted,
            allow_local_fallback=req.allow_local_fallback,
            ollama=ollama,
            remote=remote,
        )

        last_error: Exception | None = None
        fallback_used = initial_notice is not None
        fallback_notice = initial_notice

        for idx, (provider, route_reason) in enumerate(candidates):
            provider_key = _public_provider_label(provider.provider_name)
            first_token_emitted = False
            parts: list[str] = []
            terminal_chunk: StreamChunk | None = None
            stream_start = time.perf_counter()

            if idx > 0:
                fallback_used = True
                fallback_notice = (
                    f"Primary provider failed before first token; switched to {_human_provider_label(provider.provider_name)}."
                )

            try:
                for chunk in provider.generate_stream(
                    messages,
                    temperature=req.temperature,
                    max_tokens=req.max_tokens,
                ):
                    if is_cancelled and is_cancelled():
                        elapsed_ms = int(round((time.perf_counter() - stream_start) * 1000))
                        partial = "".join(parts)
                        self._persist_assistant_and_audit(
                            db=db,
                            conversation_id=conversation.id,
                            answer=partial or "[Generation cancelled by user.]",
                            provider_name=provider.provider_name,
                            model_name=provider.model_name,
                            token_usage={},
                            latency_ms=elapsed_ms,
                            citation_dicts=citation_dicts,
                            request_id=request_id,
                            mode=mode,
                            route_reason=route_reason,
                            fallback_used=fallback_used,
                            status="interrupted",
                            retrieval_ms=retrieval.retrieval_ms,
                            rerank_ms=retrieval.rerank_ms,
                        )
                        yield InferenceStreamEvent(
                            event="interrupted",
                            data={
                                "status": "interrupted",
                                "reason": "cancelled",
                                "request_id": request_id,
                                "provider": provider_key,
                                "model": provider.model_name,
                                "partial_answer": partial,
                            },
                        )
                        return

                    if chunk.text:
                        if not first_token_emitted:
                            first_token_emitted = True
                            yield InferenceStreamEvent(
                                event="meta",
                                data={
                                    "request_id": request_id,
                                    "mode": mode,
                                    "provider": provider_key,
                                    "provider_name": provider.provider_name,
                                    "provider_label": _human_provider_label(provider.provider_name),
                                    "model": chunk.model_name or provider.model_name,
                                    "conversation_id": str(conversation.id),
                                    "insufficient_evidence": False,
                                    "grounding_reason": assessment.reason,
                                    "route_reason": route_reason,
                                    "retrieval_ms": retrieval.retrieval_ms,
                                    "rerank_ms": retrieval.rerank_ms,
                                    "fallback_used": fallback_used,
                                    "fallback_notice": fallback_notice,
                                },
                            )
                        parts.append(chunk.text)
                        yield InferenceStreamEvent(event="token", data={"text": chunk.text})

                    if chunk.done:
                        terminal_chunk = chunk
                        break

                # Completed normally
                final_answer = "".join(parts).strip()
                if not final_answer:
                    raise AIProviderError("Provider returned empty stream without tokens.")

                gen_ms = (
                    terminal_chunk.latency_ms
                    if terminal_chunk and terminal_chunk.latency_ms
                    else int(round((time.perf_counter() - stream_start) * 1000))
                )
                first_ms = (
                    terminal_chunk.first_token_ms
                    if terminal_chunk and terminal_chunk.first_token_ms
                    else gen_ms
                )
                load_ms = terminal_chunk.load_duration_ms if terminal_chunk else 0
                tps = terminal_chunk.tokens_per_second if terminal_chunk else 0.0
                usage = terminal_chunk.token_usage if terminal_chunk else {}
                total_ms = int(round((time.perf_counter() - t_start) * 1000))

                self._record_cb_success(provider_key)
                assistant_msg, citations_out = self._persist_assistant_and_audit(
                    db=db,
                    conversation_id=conversation.id,
                    answer=final_answer,
                    provider_name=provider.provider_name,
                    model_name=provider.model_name,
                    token_usage=usage,
                    latency_ms=gen_ms,
                    citation_dicts=citation_dicts,
                    request_id=request_id,
                    mode=mode,
                    route_reason=route_reason,
                    fallback_used=fallback_used,
                    status="success",
                    retrieval_ms=retrieval.retrieval_ms,
                    rerank_ms=retrieval.rerank_ms,
                )
                self._record_telemetry(
                    mode=mode,
                    provider=provider_key,
                    model=provider.model_name,
                    load_duration_ms=load_ms,
                    retrieval_ms=retrieval.retrieval_ms,
                    rerank_ms=retrieval.rerank_ms,
                    first_token_ms=first_ms,
                    generation_ms=gen_ms,
                    token_count=int(usage.get("completion_tokens", 0)),
                    tokens_per_second=tps,
                    fallback_used=fallback_used,
                    timed_out=False,
                    failed=False,
                )
                yield InferenceStreamEvent(
                    event="citations",
                    data={"citations": [self._serialize_citation(c) for c in citations_out]},
                )
                yield InferenceStreamEvent(
                    event="done",
                    data={
                        "status": "success",
                        "request_id": request_id,
                        "mode": mode,
                        "provider": provider_key,
                        "provider_name": provider.provider_name,
                        "provider_label": _human_provider_label(provider.provider_name),
                        "model": provider.model_name,
                        "conversation_id": str(conversation.id),
                        "user_message_id": str(user_msg.id),
                        "assistant_message_id": str(assistant_msg.id),
                        "fallback_used": fallback_used,
                        "fallback_notice": fallback_notice,
                        "retrieval_ms": retrieval.retrieval_ms,
                        "rerank_ms": retrieval.rerank_ms,
                        "load_duration_ms": load_ms,
                        "first_token_ms": first_ms,
                        "generation_time_ms": gen_ms,
                        "total_time_ms": total_ms,
                        "token_usage": usage,
                        "tokens_per_second": tps,
                    },
                )
                return

            except Exception as exc:
                self._record_cb_failure(provider_key)
                last_error = exc
                self._record_telemetry(
                    mode=mode,
                    provider=provider_key,
                    model=provider.model_name,
                    retrieval_ms=retrieval.retrieval_ms,
                    rerank_ms=retrieval.rerank_ms,
                    generation_ms=int(round((time.perf_counter() - stream_start) * 1000)),
                    fallback_used=fallback_used,
                    timed_out=isinstance(exc, AIProviderTimeoutError),
                    failed=True,
                )
                # CRITICAL STREAMING RULE:
                # If ANY token was already yielded, NEVER switch providers or append a second answer.
                if first_token_emitted:
                    elapsed_ms = int(round((time.perf_counter() - stream_start) * 1000))
                    partial = "".join(parts)
                    self._persist_assistant_and_audit(
                        db=db,
                        conversation_id=conversation.id,
                        answer=partial,
                        provider_name=provider.provider_name,
                        model_name=provider.model_name,
                        token_usage={},
                        latency_ms=elapsed_ms,
                        citation_dicts=citation_dicts,
                        request_id=request_id,
                        mode=mode,
                        route_reason=route_reason,
                        fallback_used=fallback_used,
                        status="interrupted",
                        retrieval_ms=retrieval.retrieval_ms,
                        rerank_ms=retrieval.rerank_ms,
                    )
                    yield InferenceStreamEvent(
                        event="interrupted",
                        data={
                            "status": "interrupted",
                            "reason": "stream_error",
                            "message": f"Stream interrupted after partial output: {exc}. Please retry.",
                            "request_id": request_id,
                            "provider": provider_key,
                            "model": provider.model_name,
                            "partial_answer": partial,
                        },
                    )
                    return
                # Before first token: try next permitted candidate if available
                logger.warning(
                    "Streaming provider '%s' failed before first token: %s",
                    provider_key,
                    exc,
                )

        err_code = "model_unavailable" if isinstance(last_error, AIProviderModelError) else "provider_unavailable"
        err_details = (
            {
                "model": last_error.model_name,
                "available_models": last_error.available_models,
                "retired": last_error.retired,
            }
            if isinstance(last_error, AIProviderModelError)
            else None
        )
        yield InferenceStreamEvent(
            event="error",
            data={
                "status": "failed",
                "code": err_code,
                "message": f"Streaming failed before output started: {last_error}",
                "request_id": request_id,
                **({"details": err_details} if err_details else {}),
            },
        )

    @staticmethod
    def _serialize_citation(c: InferenceCitation) -> dict[str, Any]:
        return {
            "id": str(c.id) if c.id is not None else None,
            "reference_number": c.reference_number,
            "document_id": str(c.document_id),
            "chunk_id": str(c.chunk_id),
            "file_name_snapshot": c.file_name_snapshot,
            "file_path_snapshot": c.file_path_snapshot,
            "page_number": c.page_number,
            "relevance_score": c.relevance_score,
            "excerpt": c.excerpt,
        }
