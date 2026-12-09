"""Unit tests for Phase 3: CapabilityDetectionService and dual-mode normalization."""

import json
from types import SimpleNamespace
import uuid

import httpx
import pytest

from app.core.exceptions import ProviderUnavailableError
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.openai_provider import OpenAIProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider
from app.services.ai_providers.router import AIProviderRouter
from app.services.inference.capabilities import (
    BYTES_PER_GB,
    CapabilityDetectionService,
    GpuInfo,
    HostMemoryInfo,
    estimate_model_ram_bytes,
)
from app.services.inference.service import (
    InferenceRateLimiter,
    UnifiedInferenceRequest,
    UnifiedInferenceService,
)
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk


def test_capability_service_marks_large_model_unsuitable_on_8gb_host() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "llama3:70b",
                            "size": 40 * BYTES_PER_GB,
                            "details": {"parameter_size": "70B", "quantization_level": "Q4_K_M"},
                        }
                    ]
                },
            )
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(404)

    cap_service = CapabilityDetectionService(
        memory_probe=lambda: HostMemoryInfo(
            total_ram_bytes=8 * BYTES_PER_GB,
            available_ram_bytes=4 * BYTES_PER_GB,
            memory_load_percent=50,
        ),
        gpu_probe=lambda: GpuInfo(available=False, backend="cpu"),
        cpu_count_probe=lambda: 4,
        cpu_load_probe=lambda: None,
        ollama_binary_probe=lambda: True,
    )
    ollama = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model_name="llama3:70b",
        transport=httpx.MockTransport(handler),
    )

    report = cap_service.assess(ollama_provider=ollama)
    assert report.cpu_cores == 4
    assert report.total_ram_gb == 8.0
    assert report.gpu_available is False
    assert report.ollama_running is True
    assert report.configured_model_available is True
    assert report.local_suitable is False
    assert "exceeding safe capacity" in report.suitability_reason.lower()
    assert report.recommended_model == "llama3.2:1b"


def test_capability_service_approves_compact_model_with_headroom_and_gpu() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "llama3.2:latest",
                            "size": int(2.0 * BYTES_PER_GB),
                            "details": {"parameter_size": "3.2B", "quantization_level": "Q4_K_M"},
                        }
                    ]
                },
            )
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        return httpx.Response(404)

    cap_service = CapabilityDetectionService(
        memory_probe=lambda: HostMemoryInfo(
            total_ram_bytes=8 * BYTES_PER_GB,
            available_ram_bytes=3 * BYTES_PER_GB,
            memory_load_percent=62,
        ),
        gpu_probe=lambda: GpuInfo(available=True, name="NVIDIA RTX 4060", vram_mb=8192, backend="cuda"),
        cpu_count_probe=lambda: 4,
        cpu_load_probe=lambda: 0.4,
        ollama_binary_probe=lambda: True,
    )
    ollama = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        model_name="llama3.2:latest",
        transport=httpx.MockTransport(handler),
    )
    report = cap_service.assess(ollama_provider=ollama)
    assert report.local_suitable is True
    assert report.configured_model_loaded is True
    assert report.gpu_available is True
    assert report.acceleration_backend == "cuda"
    assert estimate_model_ram_bytes("llama3.2:latest", None) > 0


def test_auto_mode_switches_to_server_when_model_unsuitable_if_permitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.inference.service.ModelConfigRepository",
        lambda db: SimpleNamespace(
            get_active=lambda: SimpleNamespace(
                ai_mode="auto",
                local_llm_model="llama3:70b",
                cloud_llm_model="remote-default",
                cloud_consent_granted=False,
            )
        ),
    )
    monkeypatch.setattr(
        "app.services.inference.service.ConversationRepository",
        lambda db: SimpleNamespace(
            get_default_user=lambda: SimpleNamespace(id=uuid.uuid4()),
            create_conversation=lambda **k: SimpleNamespace(id=uuid.uuid4()),
            list_recent_messages=lambda cid, limit=6: [],
            add_message=lambda **k: SimpleNamespace(id=uuid.uuid4(), **k),
            add_citations=lambda **k: [],
        ),
    )
    monkeypatch.setattr(
        "app.services.inference.service.AuditLogRepository",
        lambda db: SimpleNamespace(record=lambda **k: None),
    )
    hit = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        file_name="handbook.txt",
        file_path="C:/docs/handbook.txt",
        file_extension=".txt",
        chunk_index=0,
        content="Policy requires 15 days notice.",
        token_count=8,
        page_number=1,
        section_heading=None,
        file_modified_at=None,
        keyword_score=0.9,
        vector_score=0.89,
        rerank_score=3.0,
        final_score=0.95,
    )
    monkeypatch.setattr(
        "app.services.inference.service.hybrid_search",
        lambda db, q, **k: RetrievalResponse(
            query=q,
            mode="hybrid",
            reranked=True,
            latency_ms=20,
            retrieval_ms=12,
            rerank_ms=8,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[hit],
        ),
    )

    def ollama_70b(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3:70b", "size": 40 * BYTES_PER_GB}]})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(404)

    def remote_ok(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, json={"answer": "Handled remotely [1].", "usage": {"completion_tokens": 5}})

    cap_service = CapabilityDetectionService(
        memory_probe=lambda: HostMemoryInfo(total_ram_bytes=8 * BYTES_PER_GB, available_ram_bytes=4 * BYTES_PER_GB),
        gpu_probe=lambda: GpuInfo(available=False, backend="cpu"),
        cpu_count_probe=lambda: 4,
        cpu_load_probe=lambda: None,
        ollama_binary_probe=lambda: True,
    )
    service = UnifiedInferenceService(
        ollama_provider=OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3:70b", transport=httpx.MockTransport(ollama_70b)),
        remote_provider=RemoteFastAPIProvider(base_url="https://remote.example.com", api_key="k", consent_granted=False, transport=httpx.MockTransport(remote_ok)),
        capability_service=cap_service,
        rate_limiter=InferenceRateLimiter(max_per_minute=20),
    )
    db = SimpleNamespace(commit=lambda: None)

    # Privacy restriction prevents server fallback even when local model is unsuitable
    with pytest.raises(ProviderUnavailableError, match="privacy"):
        service.generate(db, UnifiedInferenceRequest(query="Notice period?", mode="auto", allow_remote=False))

    # When permitted, switches automatically to remote server
    res = service.generate(db, UnifiedInferenceRequest(query="Notice period?", mode="auto", allow_remote=True))
    assert res.provider == "server"
    assert res.fallback_used is True


def test_legacy_router_accepts_canonical_mode_names() -> None:
    ollama = OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest")
    openai = OpenAIProvider(api_key="sk-test", consent_granted=True)

    r_local = AIProviderRouter(
        ai_mode="local",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=True,
        ollama_provider=ollama,
        openai_provider=openai,
    )
    assert r_local.select("auto").provider.provider_name == "ollama"

    r_server = AIProviderRouter(
        ai_mode="server",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=True,
        ollama_provider=ollama,
        openai_provider=openai,
    )
    assert r_server.select("auto").provider.provider_name == "openai"
