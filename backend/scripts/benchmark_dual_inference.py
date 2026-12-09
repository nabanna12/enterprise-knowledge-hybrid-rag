"""Measure actual retrieval, reranking, and dual-mode generation latency on this Windows host."""

import json
import time
from types import SimpleNamespace
import uuid

import httpx

from app.config import get_settings
from app.database import SessionLocal, initialize_default_records
from app.repositories.operations import ModelConfigRepository
from app.services.ai_providers.base import ChatMessageInput
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.remote_provider import RemoteFastAPIProvider
from app.services.inference.capabilities import CapabilityDetectionService
from app.services.retrieval.hybrid import hybrid_search


def main() -> None:
    settings = get_settings()

    with SessionLocal() as db:
        initialize_default_records(db)
        cfg_repo = ModelConfigRepository(db)
        cfg = cfg_repo.get_or_create_active()
        # Ensure clean local-first baseline
        if cfg.ai_mode != settings.AI_MODE:
            cfg = cfg_repo.update(cfg, ai_mode=settings.AI_MODE, cloud_consent_granted=False)

        cap_report = CapabilityDetectionService().assess(model_name=settings.OLLAMA_MODEL)

        # Measure hybrid retrieval + rerank latency on existing indexed corpus (if any)
        ret_res = hybrid_search(db, "annual leave equipment policy", mode="hybrid", top_k=5, candidate_k=20)

    messages = [
        ChatMessageInput(role="system", content="You are a concise enterprise assistant. Cite [1]."),
        ChatMessageInput(
            role="user",
            content="Evidence [1]: Employees receive 20 days annual leave.\nQuestion: How many days of annual leave?",
        ),
    ]

    ollama_results = {}
    for num_ctx in (2048, 4096):
        prov = OllamaProvider(
            model_name=settings.OLLAMA_MODEL,
            keep_alive=settings.OLLAMA_KEEP_ALIVE,
            num_ctx=num_ctx,
            num_thread=cap_report.recommended_num_thread,
        )
        health = prov.health_check()
        if not health.available:
            ollama_results[f"ctx_{num_ctx}"] = {"available": False, "detail": health.detail}
            continue

        # Single-shot
        single = prov.generate(messages, temperature=0.1, max_tokens=128)
        # Streaming
        chunks = list(prov.generate_stream(messages, temperature=0.1, max_tokens=128))
        terminal = next((c for c in reversed(chunks) if c.done), None)
        ollama_results[f"ctx_{num_ctx}"] = {
            "available": True,
            "single_shot": {
                "latency_ms": single.latency_ms,
                "load_duration_ms": single.load_duration_ms,
                "completion_tokens": single.token_usage.get("completion_tokens", 0),
                "tokens_per_second": single.tokens_per_second,
            },
            "streaming": {
                "first_token_ms": terminal.first_token_ms if terminal else 0,
                "latency_ms": terminal.latency_ms if terminal else 0,
                "completion_tokens": terminal.token_usage.get("completion_tokens", 0) if terminal else 0,
                "tokens_per_second": terminal.tokens_per_second if terminal else 0.0,
            },
        }

    # Simulated local-loopback FastAPI MockTransport overhead measurement for RemoteFastAPIProvider
    def fast_remote_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse = (
                'data: {"text":"20 days [1].","done":true,'
                '"usage":{"prompt_tokens":20,"completion_tokens":4,"total_tokens":24}}\n\n'
            )
            return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"answer": "20 days [1].", "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24}})

    remote = RemoteFastAPIProvider(
        base_url="https://mock-remote.local",
        api_key="bench-key",
        consent_granted=True,
        transport=httpx.MockTransport(fast_remote_handler),
    )
    t0 = time.perf_counter()
    r_single = remote.generate(messages, temperature=0.1, max_tokens=128)
    r_stream = list(remote.generate_stream(messages, temperature=0.1, max_tokens=128))
    remote_bench_ms = int(round((time.perf_counter() - t0) * 1000))

    summary = {
        "capabilities": {
            "os": cap_report.os_name,
            "cpu_cores": cap_report.cpu_cores,
            "total_ram_gb": cap_report.total_ram_gb,
            "available_ram_gb": cap_report.available_ram_gb,
            "acceleration": cap_report.acceleration_backend,
            "local_suitable": cap_report.local_suitable,
            "recommended_num_thread": cap_report.recommended_num_thread,
        },
        "retrieval": {
            "total_latency_ms": ret_res.latency_ms,
            "retrieval_ms": ret_res.retrieval_ms,
            "rerank_ms": ret_res.rerank_ms,
            "hits": len(ret_res.hits),
        },
        "local_ollama": ollama_results,
        "remote_adapter_mock_overhead": {
            "single_shot_ms": r_single.latency_ms,
            "stream_first_token_ms": r_stream[-1].first_token_ms if r_stream else 0,
            "combined_loopback_ms": remote_bench_ms,
        },
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
