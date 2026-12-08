"""Phase 10 performance benchmarks: indexing throughput, search latency, and grounding speed."""

from pathlib import Path
import time

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def test_phase10_ingestion_and_hybrid_search_performance_budgets(tmp_path: Path) -> None:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    corpus_dir = tmp_path / "perf_corpus"
    corpus_dir.mkdir()
    topics = [
        ("security_policy.md", "Zero-trust authentication requires Bearer tokens and TLS on external links."),
        ("backup_runbook.txt", "PostgreSQL snapshots run nightly at 02:00 UTC with 30-day local retention."),
        ("equipment_stipend.txt", "Full-time staff receive an 850 USD quarterly equipment stipend."),
        ("onboarding_guide.md", "New engineers complete workstation encryption and local Ollama setup on day one."),
        ("travel_policy.txt", "Client travel meal allowance is capped at 75 USD per day with receipts."),
        ("incident_response.md", "Severity-1 incidents escalate to the on-call lead within 15 minutes."),
        ("ocr_pipeline.txt", "Tesseract OCR processes scanned PDF pages only when no text layer exists."),
        ("vector_architecture.md", "Embeddings use 384-dimensional BAAI/bge-small-en-v1.5 vectors in pgvector."),
        ("compliance_audit.txt", "Financial invoices and audit trails are archived for 7 years."),
        ("network_maintenance.txt", "Guest Wi-Fi credentials rotate every Monday at 06:00 AM UTC."),
    ]
    for fname, body in topics:
        (corpus_dir / fname).write_text(f"# {fname}\n\n{body}\n", encoding="utf-8")

    source_id: str | None = None
    conversation_id: str | None = None

    with TestClient(app) as client:
        try:
            src_resp = client.post(
                "/api/v1/sources",
                json={"folder_path": str(corpus_dir), "name": "Phase 10 Perf Corpus"},
                headers=headers,
            )
            assert src_resp.status_code == 201
            source_id = src_resp.json()["id"]

            # 1. Ingestion + chunking + local CPU BGE embeddings for 10 documents
            t_ingest_start = time.perf_counter()
            scan_resp = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            ingest_elapsed = time.perf_counter() - t_ingest_start
            assert scan_resp.status_code == 202
            job = scan_resp.json()
            assert job["status"] == "completed"
            assert job["result_summary"]["extracted"] == 10
            assert job["result_summary"]["embeddings_created"] >= 10
            assert ingest_elapsed < 30.0, f"10-doc CPU ingestion took too long: {ingest_elapsed:.2f}s"

            # 2. Warm Keyword, Semantic, and Hybrid + Rerank search latency
            # Warm once so lazy models are resident
            warm_resp = client.post(
                "/api/v1/search",
                json={"query": "equipment stipend", "mode": "hybrid", "top_k": 5, "filters": {"source_ids": [source_id]}},
                headers=headers,
            )
            assert warm_resp.status_code == 200

            t_kw = time.perf_counter()
            kw_resp = client.post(
                "/api/v1/search",
                json={"query": "Severity-1 incidents", "mode": "keyword", "top_k": 5, "filters": {"source_ids": [source_id]}},
                headers=headers,
            )
            kw_ms = (time.perf_counter() - t_kw) * 1000
            assert kw_resp.status_code == 200
            assert kw_resp.json()["total_results"] >= 1
            assert kw_ms < 1000.0, f"Keyword search exceeded 1000ms: {kw_ms:.1f}ms"

            t_sem = time.perf_counter()
            sem_resp = client.post(
                "/api/v1/search",
                json={"query": "How long are financial audit records kept?", "mode": "semantic", "top_k": 5, "filters": {"source_ids": [source_id]}},
                headers=headers,
            )
            sem_ms = (time.perf_counter() - t_sem) * 1000
            assert sem_resp.status_code == 200
            assert sem_resp.json()["results"][0]["file_name"] == "compliance_audit.txt"
            assert sem_ms < 2000.0, f"Semantic search exceeded 2000ms: {sem_ms:.1f}ms"

            t_hyb = time.perf_counter()
            hyb_resp = client.post(
                "/api/v1/search",
                json={"query": "384-dimensional pgvector embeddings", "mode": "hybrid", "top_k": 5, "use_reranker": True, "filters": {"source_ids": [source_id]}},
                headers=headers,
            )
            hyb_ms = (time.perf_counter() - t_hyb) * 1000
            assert hyb_resp.status_code == 200
            assert hyb_resp.json()["results"][0]["file_name"] == "vector_architecture.md"
            assert hyb_ms < 4000.0, f"Hybrid+rerank search exceeded 4000ms: {hyb_ms:.1f}ms"

            # 3. Grounding guard fast refusal without wasting LLM cycles
            t_refusal = time.perf_counter()
            refusal_resp = client.post(
                "/api/v1/chat",
                json={"query": "traditional sourdough croissant lamination recipe", "filters": {"source_ids": [source_id]}},
                headers=headers,
            )
            refusal_ms = (time.perf_counter() - t_refusal) * 1000
            assert refusal_resp.status_code == 200
            refusal_body = refusal_resp.json()
            conversation_id = refusal_body["conversation_id"]
            assert refusal_body["insufficient_evidence"] is True
            assert refusal_body["provider_name"] == "grounding_guard"
            assert refusal_ms < 3000.0, f"Grounding guard refusal exceeded 3000ms: {refusal_ms:.1f}ms"
        finally:
            if conversation_id is not None:
                client.delete(f"/api/v1/conversations/{conversation_id}", headers=headers)
            if source_id is not None:
                client.delete(f"/api/v1/sources/{source_id}", headers=headers)
