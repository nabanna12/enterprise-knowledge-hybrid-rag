"""Regression tests for Groq retired-model migration, validation, caching, and streaming errors."""

from datetime import datetime, timezone
import json
import logging
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import get_settings
from app.core import provider_state as ps
from app.core.exceptions import ModelUnavailableError, ProviderUnavailableError
from app.core.logging import SecretRedactionFilter
from app.database import get_db
from app.main import app
from app.services.ai_providers.base import (
    AIProviderAuthError,
    AIProviderError,
    AIProviderModelError,
    ChatMessageInput,
    StreamChunk,
)
from app.services.ai_providers.groq_provider import (
    RECOMMENDED_GROQ_MODEL,
    GroqProvider,
    clear_groq_model_cache,
    is_retired_groq_model,
    pick_recommended_groq_model,
)
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.inference.reliability import ProviderCircuitBreaker
from app.services.inference.service import (
    InferenceRateLimiter,
    UnifiedInferenceRequest,
    UnifiedInferenceService,
)
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk


def _sample_hit() -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        file_name="leave_policy.pdf",
        file_path="C:/docs/leave_policy.pdf",
        file_extension=".pdf",
        chunk_index=0,
        content="Employees receive 20 days of annual leave per calendar year.",
        token_count=11,
        page_number=2,
        section_heading="Annual Leave",
        file_modified_at=datetime.now(timezone.utc),
        keyword_score=0.91,
        vector_score=0.93,
        rerank_score=3.8,
        final_score=0.96,
    )


def _patch_rag_deps(monkeypatch: pytest.MonkeyPatch, cfg_state: SimpleNamespace) -> dict:
    state: dict = {"messages": [], "audits": [], "saved_citations": []}
    user_id = uuid.uuid4()
    conv_id = uuid.uuid4()

    class FakeCfgRepo:
        def __init__(self, db) -> None:
            pass

        def get_active(self):
            return cfg_state

        def get_or_create_active(self):
            return cfg_state

        def update(self, cfg, **updates):
            for k, v in updates.items():
                if v is not None:
                    setattr(cfg, k, v)
            return cfg

    class FakeConvRepo:
        def __init__(self, db) -> None:
            pass

        def get_default_user(self):
            return SimpleNamespace(id=user_id)

        def create_conversation(self, *, user_id, title):
            return SimpleNamespace(id=conv_id, title=title)

        def list_recent_messages(self, cid, limit=6):
            return []

        def add_message(self, **kwargs):
            state["messages"].append(kwargs)
            return SimpleNamespace(id=uuid.uuid4(), **kwargs)

        def add_citations(self, *, message_id, citations):
            rows = [SimpleNamespace(id=uuid.uuid4(), **c) for c in citations]
            state["saved_citations"].extend(rows)
            return rows

    class FakeAuditRepo:
        def __init__(self, db) -> None:
            pass

        def record(self, **kwargs):
            state["audits"].append(kwargs)

    hit = _sample_hit()
    monkeypatch.setattr("app.services.inference.service.ModelConfigRepository", FakeCfgRepo)
    monkeypatch.setattr("app.services.inference.service.ConversationRepository", FakeConvRepo)
    monkeypatch.setattr("app.services.inference.service.AuditLogRepository", FakeAuditRepo)
    monkeypatch.setattr(
        "app.services.inference.service.hybrid_search",
        lambda db, query, **kwargs: RetrievalResponse(
            query=query,
            mode="hybrid",
            reranked=True,
            latency_ms=25,
            retrieval_ms=15,
            rerank_ms=10,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[hit],
        ),
    )
    state["db"] = SimpleNamespace(commit=lambda: None)
    return state


def _patch_vault(monkeypatch: pytest.MonkeyPatch, initial_key: str = "gsk_test_key_000111222333") -> dict:
    vault = {("EnterpriseKnowledgeAI", "groq_api_key"): initial_key}

    class InMemoryVault:
        pass

    monkeypatch.setattr("app.core.secrets.keyring.get_keyring", lambda: InMemoryVault())
    monkeypatch.setattr("app.core.secrets.keyring.set_password", lambda s, u, p: vault.__setitem__((s, u), p))
    monkeypatch.setattr("app.core.secrets.keyring.get_password", lambda s, u: vault.get((s, u)))
    monkeypatch.setattr("app.core.secrets.keyring.delete_password", lambda s, u: vault.pop((s, u), None))
    return vault


def test_retired_model_detection_and_conditional_replacement() -> None:
    clear_groq_model_cache()
    # 1. Retired model detected across helpers, health checks, and pre-flight validation
    assert is_retired_groq_model("llama-3.1-8b-instant") is True
    assert is_retired_groq_model("openai/gpt-oss-20b") is False
    assert RECOMMENDED_GROQ_MODEL == "openai/gpt-oss-20b"

    # 2 & 3. Pick replacement ONLY when verified in /models
    assert pick_recommended_groq_model(["whisper-large-v3", "openai/gpt-oss-20b"]) == "openai/gpt-oss-20b"
    assert pick_recommended_groq_model(["whisper-large-v3", "allam-2-7b"]) == "allam-2-7b"
    assert pick_recommended_groq_model(["llama-3.1-8b-instant"]) is None

    retired_groq = GroqProvider(
        api_key="gsk_test_1234567890",
        model_name="llama-3.1-8b-instant",
        consent_granted=True,
        enabled=True,
        validate_model_before_chat=True,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-20b"}]})
        ),
    )
    h = retired_groq.health_check(verify_remote=False)
    assert h.available is False
    assert "retired" in h.detail.lower()

    with pytest.raises(AIProviderModelError) as exc_info:
        retired_groq.generate([ChatMessageInput(role="user", content="Hello")])
    assert exc_info.value.retired is True
    assert "openai/gpt-oss-20b" in exc_info.value.available_models

    # 3. Replacement model rejected if absent from /models
    unlisted_groq = GroqProvider(
        api_key="gsk_test_1234567890",
        model_name="openai/gpt-oss-20b",
        consent_granted=True,
        enabled=True,
        validate_model_before_chat=True,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"data": [{"id": "qwen/qwen3-32b"}]})
        ),
    )
    with pytest.raises(AIProviderModelError, match="not accessible"):
        unlisted_groq.validate_configured_model()


def test_http_404_refreshes_cache_and_never_retries_or_misreports_as_network() -> None:
    clear_groq_model_cache()
    calls = {"models": 0, "chat": 0}
    listed_models = [{"id": "llama-3.1-8b-instant"}, {"id": "openai/gpt-oss-20b"}]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            calls["models"] += 1
            return httpx.Response(200, json={"data": listed_models})
        calls["chat"] += 1
        # Simulate stale cache hitting a newly retired/unavailable 404 on /chat/completions
        listed_models[:] = [{"id": "openai/gpt-oss-20b"}]
        return httpx.Response(
            404,
            json={
                "error": {
                    "message": "The model `llama-3.1-8b-instant` does not exist or you do not have access to it.",
                    "code": "model_not_found",
                }
            },
        )

    provider = GroqProvider(
        api_key="gsk_secret_never_log_404",
        model_name="custom-stale-model",
        consent_granted=True,
        enabled=True,
        transport=httpx.MockTransport(handler),
    )
    # Seed cache
    provider.list_models(use_cache=True)
    provider.list_models(use_cache=True)
    assert calls["models"] == 1  # TTL cache avoided duplicate GET /models

    # HTTP 404 invalidates cache and refreshes /models cleanly, raising AIProviderModelError
    with pytest.raises(AIProviderModelError, match="not accessible") as exc_info:
        provider.generate([ChatMessageInput(role="user", content="Hi")])
    assert calls["models"] == 2
    assert calls["chat"] == 1
    assert "openai/gpt-oss-20b" in exc_info.value.available_models
    assert "gsk_secret_never_log_404" not in str(exc_info.value)

    # HTTP 401 remains auth error; HTTP 429 remains rate limit error
    auth_groq = GroqProvider(
        api_key="gsk_bad_key_1234",
        model_name="openai/gpt-oss-20b",
        consent_granted=True,
        enabled=True,
        transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"error": {"message": "Invalid key"}})),
    )
    with pytest.raises(AIProviderAuthError, match="401"):
        auth_groq.validate_configured_model()

    rl_groq = GroqProvider(
        api_key="gsk_valid_key_1234",
        model_name="openai/gpt-oss-20b",
        consent_granted=True,
        enabled=True,
        transport=httpx.MockTransport(lambda r: httpx.Response(429, json={"error": {"message": "Rate limit"}})),
    )
    with pytest.raises(AIProviderError, match="429"):
        rl_groq.generate([ChatMessageInput(role="user", content="Hi")])


def test_db_model_detection_reconciliation_persistence_and_inference_consistency(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    clear_groq_model_cache()
    state_file = tmp_path / "cloud_provider_state.json"
    monkeypatch.setattr(ps, "DEFAULT_STATE_FILE", state_file)
    ps.update_cloud_provider_state(
        state_file=state_file,
        cloud_provider="groq",
        groq_enabled=True,
        last_fetched_models=["llama-3.1-8b-instant"],
    )
    secret_key = "gsk_super_secret_reconcile_key_999"
    _patch_vault(monkeypatch, initial_key=secret_key)

    cfg_state = SimpleNamespace(
        id=uuid.uuid4(),
        ai_mode="cloud",
        local_llm_model="llama3.2:latest",
        cloud_llm_model="llama-3.1-8b-instant",
        cloud_consent_granted=True,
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

        def get_active(self):
            return cfg_state

        def get_or_create_active(self):
            return cfg_state

        def update(self, cfg, **updates):
            for k, v in updates.items():
                if v is not None:
                    setattr(cfg, k, v)
            return cfg

    audits: list[dict] = []
    sent_models: list[str] = []
    monkeypatch.setattr("app.api.routes.settings.ModelConfigRepository", FakeCfgRepo)
    monkeypatch.setattr(
        "app.api.routes.settings.AuditLogRepository",
        lambda db: SimpleNamespace(record=lambda **k: audits.append(k)),
    )
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(commit=lambda: None)

    def mock_http_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072},
                        {"id": "openai/gpt-oss-120b", "owned_by": "OpenAI", "context_window": 131072},
                    ]
                },
            )
        body = json.loads(request.content.decode("utf-8"))
        sent_models.append(body["model"])
        if body.get("stream"):
            sse = (
                f'data: {{"model":"{body["model"]}","choices":[{{"delta":{{"content":"Annual leave is 20 days [1]."}},"finish_reason":"stop"}}]}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [{"message": {"content": "Employees receive 20 days [1]."}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    transport = httpx.MockTransport(mock_http_handler)
    orig_build_client = GroqProvider._build_client
    monkeypatch.setattr(
        GroqProvider,
        "_build_client",
        lambda self, timeout: httpx.Client(trust_env=False, timeout=timeout, transport=transport),
    )

    try:
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {get_settings().LOCAL_API_AUTH_TOKEN}"}

        # 4. Existing DB ModelConfig with retired model is detected
        get_resp = client.get("/api/v1/settings", headers=headers)
        assert get_resp.status_code == 200
        body = get_resp.json()
        assert body["groq_model"] == "llama-3.1-8b-instant"
        assert body["cloud_llm_model"] == "llama-3.1-8b-instant"
        assert body["groq_model_retired"] is True
        assert body["groq_model_available"] is False
        assert secret_key not in get_resp.text

        # Reject saving retired or unlisted model
        assert client.patch("/api/v1/settings", json={"groq_model": "llama-3.1-8b-instant"}, headers=headers).status_code == 400
        assert client.patch("/api/v1/settings", json={"groq_model": "nonexistent-model"}, headers=headers).status_code == 400

        # 5 & 7. Reconcile persists verified replacement to DB & settings response
        rec_resp = client.post("/api/v1/settings/providers/groq/reconcile", headers=headers)
        assert rec_resp.status_code == 200
        rec_json = rec_resp.json()
        assert cfg_state.cloud_llm_model == "openai/gpt-oss-20b"
        assert rec_json["groq_model"] == "openai/gpt-oss-20b"
        assert rec_json["cloud_llm_model"] == "openai/gpt-oss-20b"
        assert rec_json["groq_model_retired"] is False
        assert rec_json["groq_model_available"] is True
        assert secret_key not in rec_resp.text

        # User can also switch to another model verified in /models
        patch_resp = client.patch("/api/v1/settings", json={"groq_model": "openai/gpt-oss-120b"}, headers=headers)
        assert patch_resp.status_code == 200 and patch_resp.json()["groq_model"] == "openai/gpt-oss-120b"
        patch_back = client.patch("/api/v1/settings", json={"groq_model": "openai/gpt-oss-20b"}, headers=headers)
        assert patch_back.status_code == 200 and patch_back.json()["groq_model"] == "openai/gpt-oss-20b"

        # 6, 8, 14, 15. UnifiedInferenceService reads DB ModelConfig -> initializes GroqProvider with updated model -> preserves citations
        rag_state = _patch_rag_deps(monkeypatch, cfg_state)
        svc = UnifiedInferenceService(
            ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest"),
            capability_service=None,
            circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
            rate_limiter=InferenceRateLimiter(max_per_minute=20),
        )
        gen = svc.generate(rag_state["db"], UnifiedInferenceRequest(query="How many leave days?", mode="cloud"))
        assert gen.model == "openai/gpt-oss-20b"
        assert sent_models[-1] == "openai/gpt-oss-20b"
        assert len(gen.citations) == 1
        assert gen.citations[0].file_name_snapshot == "leave_policy.pdf"

        stream_events = list(svc.generate_stream(rag_state["db"], UnifiedInferenceRequest(query="Leave policy?", mode="cloud", stream=True)))
        assert [e.event for e in stream_events] == ["meta", "token", "citations", "done"]
        assert stream_events[0].data["model"] == "openai/gpt-oss-20b"
        assert stream_events[-1].data["model"] == "openai/gpt-oss-20b"
        assert sent_models[-1] == "openai/gpt-oss-20b"
        assert secret_key not in json.dumps(audits)
    finally:
        GroqProvider._build_client = orig_build_client
        app.dependency_overrides.clear()


def test_streaming_no_retry_after_404_and_no_switch_after_first_token_and_ollama_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_groq_model_cache()
    cfg_state = SimpleNamespace(
        id=uuid.uuid4(),
        ai_mode="cloud",
        local_llm_model="llama3.2:latest",
        cloud_llm_model="llama-3.1-8b-instant",
        cloud_consent_granted=True,
    )
    rag_state = _patch_rag_deps(monkeypatch, cfg_state)

    # 9. HTTP 404 streaming fails before first token without retries
    chat_attempts = {"n": 0}

    def err404_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-20b"}]})
        chat_attempts["n"] += 1
        return httpx.Response(404, json={"error": {"message": "Model retired", "code": "model_not_found"}})

    svc_404 = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest"),
        groq_provider=GroqProvider(
            api_key="gsk_valid_key_404_test",
            model_name="llama-3.1-8b-instant",
            consent_granted=True,
            enabled=True,
            transport=httpx.MockTransport(err404_handler),
        ),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    with pytest.raises(ModelUnavailableError):
        svc_404.generate(rag_state["db"], UnifiedInferenceRequest(query="Leave?", mode="cloud"))
    assert chat_attempts["n"] == 0  # health_check / pre-flight stopped before POST /chat/completions

    # When cached/initial health_check passes cleanly but Groq returns HTTP 404 on stream start:
    # must refresh cache, NOT retry 404, and emit model_unavailable error cleanly
    class StaleHealthy404Groq(GroqProvider):
        def health_check(self, *, verify_remote: bool = False):
            return SimpleNamespace(provider_name="groq", available=True, model_name=self.model_name, detail="Cached OK")

    direct_404 = StaleHealthy404Groq(
        api_key="gsk_valid_key_404_test",
        model_name="missing-model",
        consent_granted=True,
        enabled=True,
        validate_model_before_chat=False,
        transport=httpx.MockTransport(err404_handler),
    )
    svc_raw404 = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest"),
        groq_provider=direct_404,
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    events = list(svc_raw404.generate_stream(rag_state["db"], UnifiedInferenceRequest(query="Leave?", mode="cloud", stream=True)))
    assert events[-1].event == "error"
    assert events[-1].data["code"] == "model_unavailable"
    assert chat_attempts["n"] == 1  # No retry on 404!

    # Test single-shot retry helper directly with HTTP 404: fails immediately on attempt 1 without backoff/retry
    with pytest.raises(AIProviderModelError):
        svc_raw404._execute_with_retry(
            provider=direct_404,
            messages=[ChatMessageInput(role="user", content="Leave?")],
            temperature=0.1,
            max_tokens=100,
        )
    assert chat_attempts["n"] == 2  # Exactly 1 attempt per call (no retries)

    # 13. Mid-stream failure AFTER first token NEVER switches providers or creates duplicate messages
    class MidFailGroq(GroqProvider):
        def health_check(self, *, verify_remote: bool = False):
            return SimpleNamespace(provider_name="groq", available=True, model_name="openai/gpt-oss-20b", detail="OK")

        def generate_stream(self, messages, *, temperature=0.1, max_tokens=1024):
            yield StreamChunk(text="Partial token ", done=False, provider_name="groq", model_name="openai/gpt-oss-20b")
            raise AIProviderError("Connection dropped mid-stream")

    rag_mid = _patch_rag_deps(monkeypatch, cfg_state)
    svc_mid = UnifiedInferenceService(
        ollama_provider=OllamaProvider(
            base_url="http://127.0.0.1:11434",
            model_name="llama3.2:latest",
            transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})),
        ),
        groq_provider=MidFailGroq(api_key="gsk_valid_1234", model_name="openai/gpt-oss-20b", consent_granted=True, enabled=True),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    mid_events = list(
        svc_mid.generate_stream(
            rag_mid["db"],
            UnifiedInferenceRequest(query="Leave?", mode="cloud", allow_local_fallback=True, stream=True),
        )
    )
    assert [e.event for e in mid_events] == ["meta", "token", "interrupted"]
    assert len([m for m in rag_mid["messages"] if m["role"] == "assistant"]) == 1

    # 16. Existing Ollama local inference continues working properly
    def ollama_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        return httpx.Response(200, json={"message": {"content": "Local Ollama 20 days [1]."}, "eval_count": 6})

    rag_local = _patch_rag_deps(monkeypatch, cfg_state)
    svc_local = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(ollama_handler)),
        groq_provider=direct_404,
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    local_res = svc_local.generate(rag_local["db"], UnifiedInferenceRequest(query="Leave?", mode="local"))
    assert local_res.provider == "local"
    assert local_res.model == "llama3.2:latest"
    assert "20 days" in local_res.answer

    # Verify SecretRedactionFilter redacts keys even in model errors
    filt = SecretRedactionFilter()
    rec = logging.LogRecord("test", logging.ERROR, __file__, 1, "Failed gsk_test_secret_987654321", (), None)
    filt.filter(rec)
    assert "gsk_test_secret_987654321" not in rec.msg
