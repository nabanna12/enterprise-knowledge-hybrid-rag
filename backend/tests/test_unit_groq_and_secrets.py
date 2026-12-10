"""Unit & security tests for Windows Credential Manager secrets, GroqProvider, consent enforcement, and hybrid routing."""

from datetime import datetime, timezone
import json
import logging
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import get_settings
from app.core.exceptions import CloudConsentError, ModelUnavailableError, ProviderUnavailableError
from app.core.logging import SecretRedactionFilter
from app.core.secrets import SecretStorageError
from app.database import get_db
from app.main import app
from app.services.ai_providers.base import (
    AIProviderAuthError,
    AIProviderError,
    AIProviderTimeoutError,
    ChatMessageInput,
    StreamChunk,
)
from app.services.ai_providers.groq_provider import GroqProvider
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
        file_name="security_handbook.pdf",
        file_path="C:/docs/security_handbook.pdf",
        file_extension=".pdf",
        chunk_index=0,
        content="All remote API credentials must be stored in Windows Credential Manager.",
        token_count=12,
        page_number=4,
        section_heading="Credential Management",
        file_modified_at=datetime.now(timezone.utc),
        keyword_score=0.92,
        vector_score=0.90,
        rerank_score=3.4,
        final_score=0.95,
    )


def _patch_inference_deps(monkeypatch: pytest.MonkeyPatch, *, mode: str = "auto", consent: bool = False) -> dict:
    state: dict = {"messages": [], "audits": [], "saved_citations": []}
    user_id = uuid.uuid4()
    conv_id = uuid.uuid4()

    class FakeCfgRepo:
        def __init__(self, db) -> None:
            pass

        def get_active(self):
            return SimpleNamespace(
                id=uuid.uuid4(),
                ai_mode=mode,
                local_llm_model="llama3.2:latest",
                cloud_llm_model="openai/gpt-oss-20b",
                cloud_consent_granted=consent,
            )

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

    monkeypatch.setattr("app.services.inference.service.ModelConfigRepository", FakeCfgRepo)
    monkeypatch.setattr("app.services.inference.service.ConversationRepository", FakeConvRepo)
    monkeypatch.setattr("app.services.inference.service.AuditLogRepository", FakeAuditRepo)
    monkeypatch.setattr(
        "app.services.inference.service.hybrid_search",
        lambda db, q, **k: RetrievalResponse(
            query=q,
            mode="hybrid",
            reranked=True,
            latency_ms=25,
            retrieval_ms=15,
            rerank_ms=10,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[_sample_hit()],
        ),
    )
    state["db"] = SimpleNamespace(commit=lambda: None)
    return state


def test_groq_provider_models_completion_streaming_and_payload_compatibility() -> None:
    captured_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer gsk_test_valid_1234567890"
        if request.url.path == "/openai/v1/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072},
                        {"id": "openai/gpt-oss-120b", "owned_by": "OpenAI", "context_window": 131072},
                    ]
                },
            )
        if request.url.path == "/openai/v1/chat/completions":
            body = json.loads(request.content.decode("utf-8"))
            captured_requests.append(body)
            # Confirm unsupported OpenAI fields and AES-GCM envelopes are NEVER sent to Groq
            for forbidden in ("logprobs", "logit_bias", "top_logprobs", "encrypted", "envelope"):
                assert forbidden not in body
            if body.get("stream"):
                sse = (
                    'data: {"id":"1","model":"openai/gpt-oss-20b","choices":[{"delta":{"content":"Store keys "}}]}\n\n'
                    'data: {"id":"1","model":"openai/gpt-oss-20b","choices":[{"delta":{"content":"in Credential Manager [1]."},"finish_reason":"stop"}],"x_groq":{"usage":{"prompt_tokens":20,"completion_tokens":8,"total_tokens":28}}}\n\n'
                    "data: [DONE]\n\n"
                )
                return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-1",
                    "model": "openai/gpt-oss-20b",
                    "choices": [{"message": {"content": "Store keys securely [1]."}}],
                    "usage": {"prompt_tokens": 18, "completion_tokens": 6, "total_tokens": 24},
                },
            )
        return httpx.Response(404)

    groq = GroqProvider(
        api_key="gsk_test_valid_1234567890",
        model_name="openai/gpt-oss-20b",
        consent_granted=True,
        enabled=True,
        transport=httpx.MockTransport(handler),
    )

    probe = groq.test_connection()
    assert probe.ok is True
    assert probe.model_count == 2
    assert probe.configured_model_available is True

    models = groq.list_models()
    assert [m.id for m in models] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]

    res = groq.generate([ChatMessageInput(role="user", content="Where store keys?")], temperature=0.0)
    assert res.content == "Store keys securely [1]."
    assert res.provider_name == "groq"
    assert res.token_usage["total_tokens"] == 24
    assert captured_requests[0]["temperature"] > 0

    chunks = list(groq.generate_stream([ChatMessageInput(role="user", content="Stream please")]))
    assert "".join(c.text for c in chunks) == "Store keys in Credential Manager [1]."
    assert chunks[-1].done is True
    assert chunks[-1].token_usage["total_tokens"] == 28


@pytest.mark.parametrize(
    ("status_code", "exc_cls", "match_text"),
    [
        (401, AIProviderAuthError, "401"),
        (403, AIProviderAuthError, "403"),
        (429, AIProviderError, "429"),
        (500, AIProviderError, "500"),
    ],
)
def test_groq_provider_http_error_mapping(status_code: int, exc_cls: type[Exception], match_text: str) -> None:
    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": {"message": f"Simulated {status_code}"}})

    groq = GroqProvider(
        api_key="gsk_test_secret_123456",
        model_name="openai/gpt-oss-20b",
        consent_granted=True,
        enabled=True,
        transport=httpx.MockTransport(err_handler),
    )
    with pytest.raises(exc_cls, match=match_text) as exc_info:
        groq.generate([ChatMessageInput(role="user", content="Hi")])
    assert "gsk_test_secret" not in str(exc_info.value)

    probe = groq.test_connection()
    assert probe.ok is False
    assert "gsk_test_secret" not in probe.detail


def test_groq_provider_edge_cases_empty_timeout_missing_key_malformed_sse() -> None:
    # Missing key
    no_key = GroqProvider(api_key="", consent_granted=True)
    with pytest.raises(AIProviderAuthError, match="no API key"):
        no_key.generate([ChatMessageInput(role="user", content="Hi")])

    # Empty response
    empty_groq = GroqProvider(
        api_key="gsk_test_123456",
        consent_granted=True,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]})
        ),
    )
    with pytest.raises(AIProviderError, match="empty completion"):
        empty_groq.generate([ChatMessageInput(role="user", content="Hi")])

    # Timeout
    timeout_groq = GroqProvider(
        api_key="gsk_test_123456",
        consent_granted=True,
        transport=httpx.MockTransport(
            lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("timed out", request=r))
        ),
    )
    with pytest.raises(AIProviderTimeoutError, match="timed out"):
        timeout_groq.generate([ChatMessageInput(role="user", content="Hi")])

    # Malformed SSE JSON
    bad_sse_groq = GroqProvider(
        api_key="gsk_test_123456",
        consent_granted=True,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=b"data: {bad-json\n\n", headers={"content-type": "text/event-stream"})
        ),
    )
    with pytest.raises(AIProviderError, match="malformed SSE"):
        list(bad_sse_groq.generate_stream([ChatMessageInput(role="user", content="Hi")]))


def test_secret_storage_refuses_fail_keyring_and_redacts_groq_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import secrets as sec

    class FakeFailKeyring:
        pass

    monkeypatch.setattr(sec.keyring, "get_keyring", lambda: FakeFailKeyring())
    status = sec.get_secret_storage_status()
    assert status.available is False

    with pytest.raises(SecretStorageError, match="plaintext fallback is disabled"):
        sec.save_provider_api_key("groq", "gsk_super_secret_12345")

    filt = SecretRedactionFilter()
    rec = logging.LogRecord("test", logging.INFO, __file__, 1, "Key gsk_abcdef1234567890 failed", (), None)
    filt.filter(rec)
    assert "gsk_abcdef1234567890" not in rec.msg
    assert "[REDACTED]" in rec.msg


def test_settings_groq_secret_routes_mask_keys_and_require_auth(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    vault: dict[tuple[str, str], str] = {}
    state_file = tmp_path / "provider_state.json"

    class InMemoryVault:
        pass

    monkeypatch.setattr("app.core.secrets.keyring.get_keyring", lambda: InMemoryVault())
    monkeypatch.setattr("app.core.secrets.keyring.set_password", lambda s, u, p: vault.__setitem__((s, u), p))
    monkeypatch.setattr("app.core.secrets.keyring.get_password", lambda s, u: vault.get((s, u)))
    monkeypatch.setattr("app.core.secrets.keyring.delete_password", lambda s, u: vault.pop((s, u), None))

    from app.core import provider_state as ps

    monkeypatch.setattr(ps, "DEFAULT_STATE_FILE", state_file)

    cfg_state = SimpleNamespace(
        id=uuid.uuid4(),
        ai_mode="local",
        local_llm_model="llama3.2:latest",
        cloud_llm_model="openai/gpt-oss-20b",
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

        def get_active(self):
            return cfg_state

        def update(self, cfg, **updates):
            for k, v in updates.items():
                setattr(cfg, k, v)
            return cfg

    audits: list[dict] = []
    monkeypatch.setattr("app.api.routes.settings.ModelConfigRepository", FakeCfgRepo)
    monkeypatch.setattr(
        "app.api.routes.settings.AuditLogRepository",
        lambda db: SimpleNamespace(record=lambda **k: audits.append(k)),
    )

    def fake_test_conn(self):
        from app.services.ai_providers.groq_provider import GroqConnectionTestResult, GroqModelInfo

        return GroqConnectionTestResult(
            ok=True,
            detail="Connected to Groq (1 models available).",
            model_count=1,
            configured_model_available=True,
            models=[GroqModelInfo(id="openai/gpt-oss-20b", owned_by="OpenAI", context_window=131072)],
        )

    def fake_list_models(self):
        from app.services.ai_providers.groq_provider import GroqModelInfo

        return [GroqModelInfo(id="openai/gpt-oss-20b", owned_by="OpenAI", context_window=131072)]

    monkeypatch.setattr("app.api.routes.settings.GroqProvider.test_connection", fake_test_conn)
    monkeypatch.setattr("app.api.routes.settings.GroqProvider.list_models", fake_list_models)
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(commit=lambda: None)

    try:
        client = TestClient(app)
        token = get_settings().LOCAL_API_AUTH_TOKEN
        headers = {"Authorization": f"Bearer {token}"}
        secret_key = "gsk_very_secret_key_never_leak_99999"

        # Auth check
        assert client.put("/api/v1/settings/providers/groq/api-key", json={"api_key": secret_key}).status_code == 401
        assert client.delete("/api/v1/settings/providers/groq/api-key").status_code == 401
        assert client.post("/api/v1/settings/providers/groq/test").status_code == 401
        assert client.get("/api/v1/settings/providers/groq/models").status_code == 401

        # Save key -> key saved in keyring, NEVER returned in JSON or logs, consent remains False
        put_resp = client.put("/api/v1/settings/providers/groq/api-key", json={"api_key": secret_key}, headers=headers)
        assert put_resp.status_code == 200
        assert put_resp.json()["configured"] is True
        assert secret_key not in put_resp.text
        assert vault[("EnterpriseKnowledgeAI", "groq_api_key")] == secret_key

        get_resp = client.get("/api/v1/settings", headers=headers)
        assert get_resp.status_code == 200
        assert get_resp.json()["groq_key_configured"] is True
        assert get_resp.json()["cloud_consent_granted"] is False
        assert secret_key not in get_resp.text
        assert secret_key not in json.dumps(audits)

        # Test connection & fetch models succeed even while consent=False
        test_resp = client.post("/api/v1/settings/providers/groq/test", headers=headers)
        assert test_resp.status_code == 200 and test_resp.json()["ok"] is True

        models_resp = client.get("/api/v1/settings/providers/groq/models", headers=headers)
        assert models_resp.status_code == 200
        assert models_resp.json()["models"][0]["id"] == "openai/gpt-oss-20b"

        # Switching to cloud without consent still blocked (403)
        assert client.patch("/api/v1/settings", json={"ai_mode": "cloud"}, headers=headers).status_code == 403

        # Delete key cleanly
        del_resp = client.delete("/api/v1/settings/providers/groq/api-key", headers=headers)
        assert del_resp.status_code == 200
        assert del_resp.json()["configured"] is False
        assert ("EnterpriseKnowledgeAI", "groq_api_key") not in vault
    finally:
        app.dependency_overrides.clear()


def test_consent_cannot_be_bypassed_and_hybrid_groq_routing_preserves_citations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    groq_calls = {"count": 0}

    def groq_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/openai/v1/models":
            return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-20b"}]})
        groq_calls["count"] += 1
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse = 'data: {"choices":[{"delta":{"content":"Groq grounded answer [1]."},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "model": "openai/gpt-oss-20b",
                "choices": [{"message": {"content": "Groq grounded answer [1]."}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18},
            },
        )

    def ollama_down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("ollama stopped", request=request)

    def ollama_ok(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        return httpx.Response(200, json={"message": {"content": "Local Ollama answer [1]."}, "eval_count": 5})

    # 1. CRITICAL SECURITY FIX: allow_remote=True NEVER bypasses persisted consent=False
    state_no_consent = _patch_inference_deps(monkeypatch, mode="auto", consent=False)
    svc_no_consent = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(ollama_down)),
        groq_provider=GroqProvider(api_key="gsk_valid_123456", consent_granted=False, enabled=True, transport=httpx.MockTransport(groq_handler)),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    with pytest.raises(CloudConsentError):
        svc_no_consent.generate(
            state_no_consent["db"],
            UnifiedInferenceRequest(query="Key rule?", mode="auto", allow_remote=True),
        )
    assert groq_calls["count"] == 0

    # Local mode NEVER contacts Groq even when consent=True and key valid
    state_consent = _patch_inference_deps(monkeypatch, mode="local", consent=True)
    svc_local = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(ollama_ok)),
        groq_provider=GroqProvider(api_key="gsk_valid_123456", consent_granted=True, enabled=True, transport=httpx.MockTransport(groq_handler)),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    res_local = svc_local.generate(state_consent["db"], UnifiedInferenceRequest(query="Key rule?", mode="local"))
    assert res_local.provider == "local"
    assert res_local.provider_label == "Local AI"
    assert groq_calls["count"] == 0

    # 2. Automatic fallback to Groq when local Ollama fails & consent=True -> single message + citations intact
    svc_auto_fallback = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(ollama_down)),
        groq_provider=GroqProvider(api_key="gsk_valid_123456", consent_granted=True, enabled=True, transport=httpx.MockTransport(groq_handler)),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    res_auto = svc_auto_fallback.generate(state_consent["db"], UnifiedInferenceRequest(query="Key rule?", mode="auto"))
    assert res_auto.provider == "cloud"
    assert res_auto.provider_name == "groq"
    assert res_auto.provider_label == "Groq Cloud AI"
    assert res_auto.fallback_used is True
    assert len(res_auto.citations) == 1
    assert res_auto.citations[0].file_name_snapshot == "security_handbook.pdf"

    # 3. Streaming pre-first-token fallback to Groq (no duplicate assistant messages)
    class PreFailOllama(OllamaProvider):
        def health_check(self):
            return SimpleNamespace(provider_name="ollama", available=True, model_name="llama3.2:latest", detail="OK")

        def generate_stream(self, messages, *, temperature=0.1, max_tokens=1024):
            if False:
                yield StreamChunk(text="", done=False)
            raise AIProviderError("local fail before token")

    state_stream = _patch_inference_deps(monkeypatch, mode="auto", consent=True)
    svc_pre = UnifiedInferenceService(
        ollama_provider=PreFailOllama(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest"),
        groq_provider=GroqProvider(api_key="gsk_valid_123456", consent_granted=True, enabled=True, transport=httpx.MockTransport(groq_handler)),
        capability_service=None,
        circuit_breaker=ProviderCircuitBreaker(failure_threshold=5),
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    events = list(svc_pre.generate_stream(state_stream["db"], UnifiedInferenceRequest(query="Key rule?", mode="auto", stream=True)))
    assert [e.event for e in events] == ["meta", "token", "citations", "done"]
    assert events[0].data["provider_label"] == "Groq Cloud AI"
    assert events[0].data["fallback_used"] is True
    assert len([m for m in state_stream["messages"] if m["role"] == "assistant"]) == 1
