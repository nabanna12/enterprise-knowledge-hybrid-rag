"""Section 12 comprehensive matrix tests for Dual-Mode Local, Remote, Auto, Streaming, and Recovery."""

from datetime import datetime, timezone
import json
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import get_settings
from app.core.exceptions import ProviderUnavailableError
from app.database import get_db
from app.main import app
from app.services.ai_providers.base import (
    AIProviderError,
    AIProviderTimeoutError,
    ChatMessageInput,
    StreamChunk,
)
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider
from app.services.inference.reliability import ProviderCircuitBreaker
from app.services.inference.service import (
    InferenceRateLimiter,
    UnifiedInferenceRequest,
    UnifiedInferenceService,
)
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk


def _hit() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        file_name="remote_guide.pdf",
        file_path="C:/docs/remote_guide.pdf",
        file_extension=".pdf",
        chunk_index=0,
        content="Remote access requires VPN and MFA.",
        token_count=7,
        page_number=1,
        section_heading="Access",
        file_modified_at=datetime.now(timezone.utc),
        keyword_score=0.9,
        vector_score=0.89,
        rerank_score=3.1,
        final_score=0.93,
    )


def _patch_env(monkeypatch: pytest.MonkeyPatch, *, mode: str = "auto", consent: bool = True):
    user_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    monkeypatch.setattr(
        "app.services.inference.service.ModelConfigRepository",
        lambda db: SimpleNamespace(
            get_active=lambda: SimpleNamespace(
                ai_mode=mode,
                local_llm_model="llama3.2:latest",
                cloud_llm_model="remote-default",
                cloud_consent_granted=consent,
            )
        ),
    )
    monkeypatch.setattr(
        "app.services.inference.service.ConversationRepository",
        lambda db: SimpleNamespace(
            get_default_user=lambda: SimpleNamespace(id=user_id),
            create_conversation=lambda **k: SimpleNamespace(id=conv_id),
            list_recent_messages=lambda cid, limit=6: [],
            add_message=lambda **k: SimpleNamespace(id=uuid.uuid4(), **k),
            add_citations=lambda **k: [],
        ),
    )
    monkeypatch.setattr(
        "app.services.inference.service.AuditLogRepository",
        lambda db: SimpleNamespace(record=lambda **k: None),
    )
    monkeypatch.setattr(
        "app.services.inference.service.hybrid_search",
        lambda db, q, **k: RetrievalResponse(
            query=q,
            mode="hybrid",
            reranked=True,
            latency_ms=15,
            retrieval_ms=10,
            rerank_ms=5,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[_hit()],
        ),
    )
    return SimpleNamespace(commit=lambda: None)


def test_local_missing_model_and_invalid_json_response(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _patch_env(monkeypatch, mode="local", consent=False)

    # Model missing while Ollama itself responds
    missing_model_ollama = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model_name="nonexistent:latest",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})),
    )
    assert missing_model_ollama.health_check().available is False

    svc_missing = UnifiedInferenceService(
        ollama_provider=missing_model_ollama,
        remote_provider=RemoteFastAPIProvider(base_url="", api_key="", consent_granted=False),
        capability_service=None,
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    with pytest.raises(ProviderUnavailableError, match="Local Ollama unavailable"):
        svc_missing.generate(db, UnifiedInferenceRequest(query="VPN rule?", mode="local"))

    # Invalid/malformed Ollama chat payload
    bad_ollama = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model_name="llama3.2:latest",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
            if req.url.path == "/api/tags"
            else httpx.Response(200, content=b"not-valid-json")
        ),
    )
    with pytest.raises(AIProviderError):
        bad_ollama.generate([ChatMessageInput(role="user", content="Hi")])


def test_remote_timeout_503_and_midstream_interruption(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _patch_env(monkeypatch, mode="server", consent=True)

    # Timeout
    remote_timeout = RemoteFastAPIProvider(
        base_url="https://remote.example.com",
        api_key="k",
        consent_granted=True,
        transport=httpx.MockTransport(
            lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=req))
        ),
    )
    with pytest.raises(AIProviderTimeoutError):
        remote_timeout.generate([ChatMessageInput(role="user", content="Hi")])

    # Server 503 unavailable -> ProviderUnavailableError
    remote_503 = RemoteFastAPIProvider(
        base_url="https://remote.example.com",
        api_key="k",
        consent_granted=True,
        transport=httpx.MockTransport(lambda req: httpx.Response(503, json={"detail": "Overloaded"})),
    )
    svc_503 = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest"),
        remote_provider=remote_503,
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    with pytest.raises(ProviderUnavailableError):
        svc_503.generate(db, UnifiedInferenceRequest(query="VPN rule?", mode="server", allow_remote=True))

    # Remote mid-stream interruption does not duplicate via local fallback
    class MidStreamRemote(RemoteFastAPIProvider):
        def health_check(self, *, verify_remote: bool = True):
            return super().health_check(verify_remote=False)

        def generate_stream(self, messages, *, temperature=0.1, max_tokens=1024):
            yield StreamChunk(text="Remote start ", done=False, provider_name="server", model_name="remote-default")
            raise AIProviderError("remote stream reset")

    local_ok = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model_name="llama3.2:latest",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        ),
    )
    svc_mid = UnifiedInferenceService(
        ollama_provider=local_ok,
        remote_provider=MidStreamRemote(base_url="https://remote.example.com", api_key="k", consent_granted=True),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    events = list(
        svc_mid.generate_stream(
            db,
            UnifiedInferenceRequest(
                query="VPN rule?",
                mode="server",
                stream=True,
                allow_remote=True,
                allow_local_fallback=True,
            ),
        )
    )
    assert [e.event for e in events] == ["meta", "token", "interrupted"]
    assert events[-1].data["partial_answer"] == "Remote start "


def test_auto_mode_both_unavailable_and_provider_recovery(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _patch_env(monkeypatch, mode="auto", consent=True)
    state = {"local_up": False}

    def dynamic_local(request: httpx.Request) -> httpx.Response:
        if not state["local_up"]:
            raise httpx.ConnectError("down", request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        if request.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": "Recovered local [1]."}, "eval_count": 4})
        return httpx.Response(404)

    def remote_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, json={"answer": "Fallback remote [1].", "usage": {"completion_tokens": 4}})

    def remote_down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("remote unreachable", request=request)

    # Both unavailable -> clear offline error
    svc_offline = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(dynamic_local)),
        remote_provider=RemoteFastAPIProvider(base_url="https://remote.example.com", api_key="k", consent_granted=True, transport=httpx.MockTransport(remote_down)),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    with pytest.raises(ProviderUnavailableError, match="Both local and remote"):
        svc_offline.generate(db, UnifiedInferenceRequest(query="VPN rule?", mode="auto", allow_remote=True))

    # Auto falls back to server when local down, then returns to local when local recovers
    svc_recover = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(dynamic_local)),
        remote_provider=RemoteFastAPIProvider(base_url="https://remote.example.com", api_key="k", consent_granted=True, transport=httpx.MockTransport(remote_handler)),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    r1 = svc_recover.generate(db, UnifiedInferenceRequest(query="VPN rule?", mode="auto", allow_remote=True))
    assert r1.provider == "server" and r1.fallback_used is True

    state["local_up"] = True
    r2 = svc_recover.generate(db, UnifiedInferenceRequest(query="VPN rule?", mode="auto", allow_remote=True))
    assert r2.provider == "local" and r2.fallback_used is False


def test_streaming_cancellation_and_pre_first_token_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _patch_env(monkeypatch, mode="auto", consent=True)

    # 1. Pre-first-token failure switches cleanly without duplicating tokens
    class PreFailLocal(OllamaProvider):
        def health_check(self):
            return SimpleNamespace(provider_name="ollama", available=True, model_name="llama3.2:latest", detail="OK")

        def generate_stream(self, messages, *, temperature=0.1, max_tokens=1024):
            if False:
                yield  # pragma: no cover
            raise AIProviderError("failed before first token")

    def sse_remote(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/health":
            return httpx.Response(200, json={"status": "ok"})
        sse = 'data: {"text":"Clean server fallback.","done":true,"usage":{"completion_tokens":4}}\n\n'
        return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})

    svc_pre = UnifiedInferenceService(
        ollama_provider=PreFailLocal(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest"),
        remote_provider=RemoteFastAPIProvider(base_url="https://remote.example.com", api_key="k", consent_granted=True, transport=httpx.MockTransport(sse_remote)),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    events_pre = list(svc_pre.generate_stream(db, UnifiedInferenceRequest(query="VPN?", mode="auto", stream=True, allow_remote=True)))
    assert [e.event for e in events_pre] == ["meta", "token", "citations", "done"]
    assert events_pre[0].data["fallback_used"] is True
    assert events_pre[1].data["text"] == "Clean server fallback."

    # 2. Cancellation after first token emits interrupted with reason=cancelled
    class MultiTokenLocal(OllamaProvider):
        def health_check(self):
            return SimpleNamespace(provider_name="ollama", available=True, model_name="llama3.2:latest", detail="OK")

        def generate_stream(self, messages, *, temperature=0.1, max_tokens=1024):
            yield StreamChunk(text="First ", done=False, provider_name="ollama", model_name="llama3.2:latest")
            yield StreamChunk(text="Second ", done=False, provider_name="ollama", model_name="llama3.2:latest")
            yield StreamChunk(text="", done=True, provider_name="ollama", model_name="llama3.2:latest")

    svc_cancel = UnifiedInferenceService(
        ollama_provider=MultiTokenLocal(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest"),
        remote_provider=RemoteFastAPIProvider(base_url="", api_key="", consent_granted=False),
        capability_service=None,
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    calls = {"n": 0}

    def cancel_after_one() -> bool:
        calls["n"] += 1
        return calls["n"] >= 2

    events_cancel = list(
        svc_cancel.generate_stream(
            db,
            UnifiedInferenceRequest(query="VPN?", mode="local", stream=True),
            is_cancelled=cancel_after_one,
        )
    )
    assert events_cancel[-1].event == "interrupted"
    assert events_cancel[-1].data["reason"] == "cancelled"


def test_settings_route_enforces_server_consent_and_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_state = SimpleNamespace(
        id=uuid.uuid4(),
        ai_mode="local",
        local_llm_model="llama3.2:latest",
        cloud_llm_model="gpt-4o-mini",
        cloud_consent_granted=False,
        embedding_model="BAAI/bge-small-en-v1.5",
        embedding_dimension=384,
        reranker_model="cross-encoder/ms-marco-MiniLM-L-6-v2",
        chunk_size_tokens=600,
        chunk_overlap_tokens=90,
        updated_at=datetime.now(timezone.utc),
    )

    class FakeCfgRepo:
        def __init__(self, db) -> None:
            pass

        def get_or_create_active(self):
            return cfg_state

        def update(self, cfg, **updates):
            for k, v in updates.items():
                setattr(cfg, k, v)
            return cfg

    monkeypatch.setattr("app.api.routes.settings.ModelConfigRepository", FakeCfgRepo)
    monkeypatch.setattr("app.api.routes.settings.AuditLogRepository", lambda db: SimpleNamespace(record=lambda **k: None))
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(commit=lambda: None)

    try:
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {get_settings().LOCAL_API_AUTH_TOKEN}"}

        # Switching to server without consent -> 403 cloud_consent_required
        r_no_consent = client.patch("/api/v1/settings", json={"ai_mode": "server"}, headers=headers)
        assert r_no_consent.status_code == 403

        # Switching to auto without consent -> 200 (safe because allow_remote stays disabled)
        r_auto = client.patch("/api/v1/settings", json={"ai_mode": "auto"}, headers=headers)
        assert r_auto.status_code == 200
        assert r_auto.json()["ai_mode"] == "auto"

        # Switching to server with consent when backend remote key/URL not configured -> 503
        r_no_cfg = client.patch(
            "/api/v1/settings",
            json={"ai_mode": "server", "cloud_consent_granted": True},
            headers=headers,
        )
        assert r_no_cfg.status_code == 503
    finally:
        app.dependency_overrides.clear()
