"""Unit and HTTP route tests for Phase 4: circuit breaker, telemetry, Celery retries, and inference API."""

import json
import time
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

from app.api.routes.inference import get_unified_inference_service
from app.config import get_settings
from app.database import get_db
from app.main import app
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider
from app.services.inference.capabilities import BYTES_PER_GB, CapabilityDetectionService, GpuInfo, HostMemoryInfo
from app.services.inference.reliability import ProviderCircuitBreaker, RequestIdempotencyStore
from app.services.inference.service import InferenceRateLimiter, UnifiedInferenceRequest, UnifiedInferenceService
from app.services.inference.telemetry import InferenceTelemetryStore
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk
from app.workers import tasks


def test_circuit_breaker_trips_and_recovers() -> None:
    cb = ProviderCircuitBreaker(failure_threshold=2, reset_seconds=1)
    assert cb.is_open("local") is False

    cb.record_failure("local")
    assert cb.is_open("local") is False
    cb.record_failure("local")
    assert cb.is_open("local") is True
    assert cb.get_status()["local"]["state"] == "open"
    assert cb.get_status()["local"]["total_trips"] == 1

    time.sleep(1.05)
    assert cb.is_open("local") is False
    assert cb.get_status()["local"]["state"] == "half_open"

    cb.record_success("local")
    assert cb.get_status()["local"]["state"] == "closed"
    assert cb.get_status()["local"]["consecutive_failures"] == 0


def test_telemetry_store_records_metrics_without_prompts() -> None:
    store = InferenceTelemetryStore(history_limit=10)
    store.record(
        mode="auto",
        provider="local",
        model="llama3.2:latest",
        load_duration_ms=12,
        retrieval_ms=30,
        rerank_ms=15,
        first_token_ms=120,
        generation_ms=480,
        token_count=24,
        tokens_per_second=50.0,
        fallback_used=False,
        timed_out=False,
        failed=False,
    )
    store.record(
        mode="auto",
        provider="server",
        model="remote-default",
        retrieval_ms=20,
        rerank_ms=10,
        generation_ms=300,
        token_count=30,
        tokens_per_second=100.0,
        fallback_used=True,
        timed_out=True,
        failed=True,
    )
    snap = store.snapshot()
    assert snap["total_requests"] == 2
    assert snap["timeout_count"] == 1
    assert snap["fallback_count"] == 1
    assert snap["failure_count"] == 1
    assert snap["last_provider_used"] == "server"
    assert snap["averages"]["retrieval_ms"] == 25.0
    assert snap["averages"]["tokens_per_second"] == 50.0


def test_celery_background_tasks_have_bounded_retries() -> None:
    for task_fn in (
        tasks.scan_and_extract_source,
        tasks.sync_authorized_file_task,
        tasks.remove_authorized_file_task,
        tasks.reconcile_sources_task,
    ):
        assert task_fn.max_retries == 3
        assert task_fn.retry_backoff is True


def test_inference_routes_auth_generate_capabilities_and_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"generate": 0}
    user_id = uuid.uuid4()
    conv_id = uuid.uuid4()

    class FakeModelCfgRepo:
        def __init__(self, db) -> None:
            pass

        def get_active(self):
            return SimpleNamespace(
                ai_mode="auto",
                local_llm_model="llama3.2:latest",
                cloud_llm_model="remote-default",
                cloud_consent_granted=False,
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
            return SimpleNamespace(id=uuid.uuid4(), **kwargs)

        def add_citations(self, *, message_id, citations):
            return [SimpleNamespace(id=uuid.uuid4(), **c) for c in citations]

    class FakeAuditRepo:
        def __init__(self, db) -> None:
            pass

        def record(self, **kwargs):
            pass

    hit = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        file_name="policy.pdf",
        file_path="C:/docs/policy.pdf",
        file_extension=".pdf",
        chunk_index=0,
        content="Sick leave requires manager notification.",
        token_count=6,
        page_number=1,
        section_heading="Sick Leave",
        file_modified_at=None,
        keyword_score=0.9,
        vector_score=0.91,
        rerank_score=3.2,
        final_score=0.94,
    )
    monkeypatch.setattr("app.services.inference.service.ModelConfigRepository", FakeModelCfgRepo)
    monkeypatch.setattr("app.services.inference.service.ConversationRepository", FakeConvRepo)
    monkeypatch.setattr("app.services.inference.service.AuditLogRepository", FakeAuditRepo)
    monkeypatch.setattr("app.api.routes.inference.ModelConfigRepository", FakeModelCfgRepo)
    monkeypatch.setattr(
        "app.services.inference.service.hybrid_search",
        lambda db, q, **k: RetrievalResponse(
            query=q,
            mode="hybrid",
            reranked=True,
            latency_ms=30,
            retrieval_ms=18,
            rerank_ms=12,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[hit],
        ),
    )

    def ollama_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest", "size": 2 * BYTES_PER_GB}]})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        if request.url.path == "/api/chat":
            calls["generate"] += 1
            body = json.loads(request.content.decode("utf-8"))
            if body.get("stream"):
                ndjson = "\n".join(
                    [
                        json.dumps({"message": {"content": "Notify manager "}, "done": False}),
                        json.dumps({"message": {"content": "[1]."}, "done": True, "eval_count": 5}),
                    ]
                )
                return httpx.Response(200, content=ndjson.encode("utf-8"))
            return httpx.Response(200, json={"message": {"content": "Notify manager [1]."}, "eval_count": 6})
        return httpx.Response(404)

    cap_service = CapabilityDetectionService(
        memory_probe=lambda: HostMemoryInfo(total_ram_bytes=8 * BYTES_PER_GB, available_ram_bytes=4 * BYTES_PER_GB, memory_load_percent=50),
        gpu_probe=lambda: GpuInfo(available=False, backend="cpu"),
        cpu_count_probe=lambda: 4,
        cpu_load_probe=lambda: None,
        ollama_binary_probe=lambda: True,
    )
    telemetry = InferenceTelemetryStore()
    cb = ProviderCircuitBreaker(failure_threshold=2, reset_seconds=30)
    idempotency = RequestIdempotencyStore()

    fake_service = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest", transport=httpx.MockTransport(ollama_handler)),
        remote_provider=RemoteFastAPIProvider(base_url="", api_key="", consent_granted=False),
        capability_service=cap_service,
        circuit_breaker=cb,
        telemetry_recorder=telemetry,
        idempotency_store=idempotency,
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )

    fake_db = SimpleNamespace(commit=lambda: None)
    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[get_unified_inference_service] = lambda: fake_service

    try:
        client = TestClient(app)
        token = get_settings().LOCAL_API_AUTH_TOKEN
        headers = {"Authorization": f"Bearer {token}"}

        # Unauthenticated request blocked
        assert client.post("/api/v1/inference/generate", json={"query": "Sick leave?"}).status_code == 401

        # Single-shot request + idempotency check
        payload = {"query": "What is the sick leave rule?", "mode": "auto", "request_id": "req-idem-1"}
        r1 = client.post("/api/v1/inference/generate", json=payload, headers=headers)
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["provider"] == "local"
        assert d1["status"] == "success"
        assert d1["retrieval_ms"] == 18 and d1["rerank_ms"] == 12
        assert len(d1["citations"]) == 1

        r2 = client.post("/api/v1/inference/generate", json=payload, headers=headers)
        assert r2.status_code == 200
        assert calls["generate"] == 1  # Idempotency prevented duplicate execution

        # Streaming SSE request
        with client.stream(
            "POST",
            "/api/v1/inference/generate",
            json={"query": "Stream sick leave", "mode": "auto", "stream": True},
            headers=headers,
        ) as stream_resp:
            assert stream_resp.status_code == 200
            raw_sse = "".join(stream_resp.iter_text())
        assert "event: meta" in raw_sse
        assert "event: token" in raw_sse
        assert "Notify manager " in raw_sse
        assert "event: citations" in raw_sse
        assert "event: done" in raw_sse

        # Capabilities endpoint
        caps_resp = client.get("/api/v1/inference/capabilities", headers=headers)
        assert caps_resp.status_code == 200
        assert caps_resp.json()["local_suitable"] is True

        # Diagnostics endpoint
        diag_resp = client.get("/api/v1/inference/diagnostics", headers=headers)
        assert diag_resp.status_code == 200
        diag = diag_resp.json()
        assert diag["telemetry"]["total_requests"] == 2
        assert diag["circuit_breaker"]["local"]["state"] == "closed"
        assert "sick leave" not in json.dumps(diag).lower()
    finally:
        app.dependency_overrides.clear()
