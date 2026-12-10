"""Unit tests for Phase 2: OllamaProvider streaming, RemoteFastAPIProvider, and UnifiedInferenceService."""

import base64
from datetime import datetime, timezone
import json
from types import SimpleNamespace
import uuid

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx
import pytest

from app.core.exceptions import AppError, CloudConsentError, ProviderUnavailableError
from app.services.ai_providers.base import (
    AIProviderAuthError,
    AIProviderError,
    AIProviderTimeoutError,
    ChatMessageInput,
)
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider
from app.services.inference.service import (
    InferenceRateLimiter,
    UnifiedInferenceRequest,
    UnifiedInferenceService,
    normalize_inference_mode,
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
        content="Employees receive 20 days of annual paid leave per calendar year.",
        token_count=12,
        page_number=2,
        section_heading="Annual Leave",
        file_modified_at=datetime.now(timezone.utc),
        keyword_score=0.85,
        vector_score=0.88,
        rerank_score=2.5,
        final_score=0.92,
        matched_by=["keyword", "semantic"],
    )


def _patch_rag_dependencies(monkeypatch: pytest.MonkeyPatch, *, active_mode: str = "auto", consent: bool = False) -> dict:
    """Stub DB repositories and hybrid_search so unit tests stay offline and DB-free."""
    recorded: dict = {"messages": [], "audits": []}
    conv_id = uuid.uuid4()
    user_id = uuid.uuid4()

    class FakeModelCfgRepo:
        def __init__(self, db) -> None:
            pass

        def get_active(self):
            return SimpleNamespace(
                ai_mode=active_mode,
                local_llm_model="llama3.2:latest",
                cloud_llm_model="remote-default",
                cloud_consent_granted=consent,
            )

    class FakeConvRepo:
        def __init__(self, db) -> None:
            pass

        def get_default_user(self):
            return SimpleNamespace(id=user_id)

        def create_conversation(self, *, user_id, title):
            return SimpleNamespace(id=conv_id, title=title)

        def get_by_id(self, cid):
            return SimpleNamespace(id=cid, title="Existing")

        def list_recent_messages(self, cid, limit=6):
            return []

        def add_message(self, **kwargs):
            msg = SimpleNamespace(id=uuid.uuid4(), **kwargs)
            recorded["messages"].append(kwargs)
            return msg

        def add_citations(self, *, message_id, citations):
            return [SimpleNamespace(id=uuid.uuid4(), **c) for c in citations]

    class FakeAuditRepo:
        def __init__(self, db) -> None:
            pass

        def record(self, **kwargs):
            recorded["audits"].append(kwargs)

    class FakeDB:
        def commit(self):
            pass

    monkeypatch.setattr("app.services.inference.service.ModelConfigRepository", FakeModelCfgRepo)
    monkeypatch.setattr("app.services.inference.service.ConversationRepository", FakeConvRepo)
    monkeypatch.setattr("app.services.inference.service.AuditLogRepository", FakeAuditRepo)
    monkeypatch.setattr(
        "app.services.inference.service.hybrid_search",
        lambda db, query, **kwargs: RetrievalResponse(
            query=query,
            mode="hybrid",
            reranked=True,
            latency_ms=42,
            retrieval_ms=28,
            rerank_ms=14,
            keyword_candidates=4,
            semantic_candidates=5,
            hits=[_sample_hit()],
        ),
    )
    recorded["db"] = FakeDB()
    return recorded


def test_ollama_provider_single_shot_and_streaming() -> None:
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "llama3.2:latest",
                            "size": 2_000_000_000,
                            "details": {"parameter_size": "3B", "quantization_level": "Q4_K_M"},
                        }
                    ]
                },
            )
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            captured_payloads.append(body)
            if body.get("stream"):
                ndjson = "\n".join(
                    [
                        json.dumps({"message": {"content": "20 days "}, "done": False}),
                        json.dumps(
                            {
                                "message": {"content": "of leave."},
                                "done": True,
                                "prompt_eval_count": 30,
                                "eval_count": 10,
                                "load_duration": 5_000_000,
                                "eval_duration": 500_000_000,
                            }
                        ),
                    ]
                )
                return httpx.Response(200, content=ndjson.encode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "message": {"content": "Employees receive 20 days."},
                    "prompt_eval_count": 25,
                    "eval_count": 6,
                    "load_duration": 4_000_000,
                    "eval_duration": 300_000_000,
                },
            )
        return httpx.Response(404)

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model_name="llama3.2:latest",
        keep_alive="10m",
        num_ctx=2048,
        num_thread=2,
        transport=httpx.MockTransport(handler),
    )

    health = provider.health_check()
    assert health.available is True
    models = provider.get_installed_models_info()
    assert len(models) == 1 and models[0].is_loaded is True

    res = provider.generate([ChatMessageInput(role="user", content="Leave policy?")])
    assert res.content == "Employees receive 20 days."
    assert res.load_duration_ms == 4
    assert res.tokens_per_second == 20.0
    assert captured_payloads[0]["keep_alive"] == "10m"
    assert captured_payloads[0]["options"]["num_ctx"] == 2048
    assert captured_payloads[0]["options"]["num_thread"] == 2

    chunks = list(provider.generate_stream([ChatMessageInput(role="user", content="Leave policy?")]))
    assert "".join(c.text for c in chunks) == "20 days of leave."
    assert chunks[-1].done is True
    assert chunks[-1].load_duration_ms == 5
    assert chunks[-1].tokens_per_second == 20.0


def test_ollama_provider_timeout_maps_to_timeout_error() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model_name="llama3.2:latest",
        transport=httpx.MockTransport(timeout_handler),
    )
    with pytest.raises(AIProviderTimeoutError):
        provider.generate([ChatMessageInput(role="user", content="Hi")])


def test_remote_provider_https_consent_auth_encryption_and_sse() -> None:
    # Rejects plaintext HTTP unless explicitly enabled
    http_provider = RemoteFastAPIProvider(
        base_url="http://remote.example.com",
        api_key="secret-token",
        consent_granted=True,
        allow_insecure_http=False,
    )
    assert http_provider.health_check().available is False
    with pytest.raises(AIProviderError, match="HTTPS"):
        http_provider.generate([ChatMessageInput(role="user", content="Hi")])

    # Blocks when consent is false
    no_consent = RemoteFastAPIProvider(
        base_url="https://remote.example.com",
        api_key="secret-token",
        consent_granted=False,
    )
    with pytest.raises(AIProviderAuthError, match="permission"):
        no_consent.generate([ChatMessageInput(role="user", content="Hi")])

    # Verifies AES-256-GCM envelope encryption + Bearer auth + SSE streaming
    aes_key = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode("ascii")
    seen_auth: list[str] = []
    decrypted_envelopes: list[dict] = []

    def remote_handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        if request.url.path == "/api/v1/health":
            return httpx.Response(200, json={"status": "ok"})
        body = json.loads(request.content.decode("utf-8"))
        assert body["encrypted"] is True
        env = body["envelope"]
        plaintext = AESGCM(base64.b64decode(aes_key)).decrypt(
            base64.b64decode(env["nonce"]),
            base64.b64decode(env["ciphertext"]),
            None,
        )
        inner = json.loads(plaintext.decode("utf-8"))
        decrypted_envelopes.append(inner)
        if inner.get("stream"):
            sse = (
                'data: {"text":"Remote ","done":false}\n\n'
                'data: {"text":"answer.","done":true,"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "answer": "Single-shot remote reply.",
                "model": "remote-llama-70b",
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            },
        )

    remote = RemoteFastAPIProvider(
        base_url="https://remote.example.com",
        api_key="super-secret-remote-key",
        consent_granted=True,
        payload_encryption_key=aes_key,
        transport=httpx.MockTransport(remote_handler),
    )
    assert remote.health_check().available is True
    out = remote.generate([ChatMessageInput(role="user", content="Explain policy")])
    assert out.content == "Single-shot remote reply."
    assert out.provider_name == "server"
    assert seen_auth[0] == "Bearer super-secret-remote-key"
    assert decrypted_envelopes[0]["messages"][0]["content"] == "Explain policy"

    streamed = list(remote.generate_stream([ChatMessageInput(role="user", content="Stream please")]))
    assert "".join(c.text for c in streamed) == "Remote answer."
    assert streamed[-1].done is True
    assert streamed[-1].token_usage["total_tokens"] == 15


def test_remote_provider_auth_401_maps_to_auth_error() -> None:
    def unauth_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Invalid bearer token"})

    remote = RemoteFastAPIProvider(
        base_url="https://remote.example.com",
        api_key="bad-key",
        consent_granted=True,
        transport=httpx.MockTransport(unauth_handler),
    )
    with pytest.raises(AIProviderAuthError):
        remote.generate([ChatMessageInput(role="user", content="Hi")])


def test_unified_service_modes_validation_rate_limit_and_streaming_no_duplicate_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert normalize_inference_mode("local_only") == "local"
    assert normalize_inference_mode("cloud_only") == "cloud"
    assert normalize_inference_mode("server") == "server"
    assert normalize_inference_mode("hybrid") == "auto"

    recorded = _patch_rag_dependencies(monkeypatch, consent=True)
    db = recorded["db"]

    def healthy_ollama(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        if request.url.path == "/api/chat":
            return httpx.Response(
                200,
                json={"message": {"content": "Local grounded answer [1]."}, "eval_count": 8},
            )
        return httpx.Response(404)

    def healthy_remote(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(
            200,
            json={"answer": "Server grounded answer [1].", "usage": {"completion_tokens": 7}},
        )

    def down_transport(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    # 1. Local mode succeeds locally and audit log never leaks query text
    service_local = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(healthy_ollama)),
        remote_provider=RemoteFastAPIProvider(base_url="https://remote.example.com", api_key="k", consent_granted=True, transport=httpx.MockTransport(healthy_remote)),
        capability_service=None,
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    res_local = service_local.generate(db, UnifiedInferenceRequest(query="What is leave?", mode="local"))
    assert res_local.provider == "local"
    assert res_local.fallback_used is False
    assert res_local.retrieval_ms == 28 and res_local.rerank_ms == 14
    assert "What is leave?" not in json.dumps(recorded["audits"][-1]["details"])

    # 2. Auto mode: local down + allow_remote=False -> raises ProviderUnavailableError (privacy blocked)
    service_auto_down = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(down_transport)),
        remote_provider=RemoteFastAPIProvider(base_url="https://remote.example.com", api_key="k", consent_granted=True, transport=httpx.MockTransport(healthy_remote)),
        capability_service=None,
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    with pytest.raises(ProviderUnavailableError, match="privacy"):
        service_auto_down.generate(db, UnifiedInferenceRequest(query="Annual leave?", mode="auto", allow_remote=False))

    # 3. Auto mode: local down + allow_remote=True -> falls back cleanly to server
    res_fallback = service_auto_down.generate(
        db,
        UnifiedInferenceRequest(query="Annual leave?", mode="auto", allow_remote=True),
    )
    assert res_fallback.provider == "server"
    assert res_fallback.fallback_used is True

    # 4. Server mode without permission -> CloudConsentError
    with pytest.raises(CloudConsentError):
        service_local.generate(db, UnifiedInferenceRequest(query="Annual leave?", mode="server", allow_remote=False))

    # 5. Streaming mid-stream interruption after first token MUST NOT switch to server
    def failing_midstream_ollama(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        if request.url.path == "/api/chat":
            raise httpx.ReadError("socket reset mid-stream", request=request)
        return httpx.Response(404)

    class MidStreamLocalProvider(OllamaProvider):
        def health_check(self):
            return super().health_check()

        def generate_stream(self, messages, *, temperature=0.1, max_tokens=1024):
            from app.services.ai_providers.base import StreamChunk

            yield StreamChunk(text="Partial local ", done=False, provider_name="ollama", model_name="llama3.2:latest")
            raise AIProviderError("connection dropped mid-stream")

    stream_service = UnifiedInferenceService(
        ollama_provider=MidStreamLocalProvider(
            base_url="http://127.0.0.1:11434",
            model_name="llama3.2:latest",
            transport=httpx.MockTransport(failing_midstream_ollama),
        ),
        remote_provider=RemoteFastAPIProvider(
            base_url="https://remote.example.com",
            api_key="k",
            consent_granted=True,
            transport=httpx.MockTransport(healthy_remote),
        ),
        capability_service=None,
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    events = list(
        stream_service.generate_stream(
            db,
            UnifiedInferenceRequest(query="Annual leave?", mode="auto", stream=True, allow_remote=True),
        )
    )
    event_names = [e.event for e in events]
    assert event_names == ["meta", "token", "interrupted"]
    assert events[-1].data["partial_answer"] == "Partial local "
    assert "Server grounded answer" not in json.dumps([e.data for e in events])

    # 6. Rate limiter & validation checks
    tight_limiter = InferenceRateLimiter(max_per_minute=1)
    service_tight = UnifiedInferenceService(
        ollama_provider=service_local._ollama_override,
        remote_provider=service_local._remote_override,
        capability_service=None,
        rate_limiter=tight_limiter,
    )
    service_tight.generate(db, UnifiedInferenceRequest(query="First", mode="local"))
    with pytest.raises(AppError, match="rate limit"):
        service_tight.generate(db, UnifiedInferenceRequest(query="Second", mode="local"))
    with pytest.raises(AppError, match="empty"):
        service_local.generate(db, UnifiedInferenceRequest(query="   ", mode="local"))
