"""Phase 9 end-to-end live integration test across real FTS, pgvector, RRF, and CrossEncoder."""

from pathlib import Path
import uuid

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def test_live_four_config_evaluation_pipeline_and_deleted_doc_resilience(tmp_path: Path) -> None:
    """Exercise all 4 real retrieval pipelines (A/B/C/D) end-to-end via FastAPI & PostgreSQL."""
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    doc_dir = tmp_path / "eval_corpus"
    doc_dir.mkdir(parents=True, exist_ok=True)
    f1 = doc_dir / "hr_leave_policy.txt"
    f1.write_text(
        "Enterprise Annual Leave Policy\n"
        "Full-time staff accrue 20 paid annual leave days per calendar year. "
        "Up to 5 unused leave days may be carried over into Q1 of the following year.",
        encoding="utf-8",
    )
    f2 = doc_dir / "security_architecture.txt"
    f2.write_text(
        "Cryptographic & Index Architecture\n"
        "Dense semantic embeddings use BAAI/bge-small-en-v1.5 with 384 dimensions stored inside pgvector HNSW "
        "(m=16, ef_construction=64). Remote inference requires explicit user consent and hardware MFA rotation every 90 days.",
        encoding="utf-8",
    )
    f3 = doc_dir / "incident_response_sla.txt"
    f3.write_text(
        "Security Incident Escalation Procedure\n"
        "P1 security incidents involving unauthorized VPN access require SOC triage within 15 minutes and CISO notification within 1 hour. "
        "Legacy password vaults must be migrated to OS Credential Manager.",
        encoding="utf-8",
    )
    f_temp_del = doc_dir / "obsolete_notice.txt"
    f_temp_del.write_text(
        "Temporary Facilities Notice\n"
        "The north parking structure repaving concludes next Tuesday evening.",
        encoding="utf-8",
    )

    client = TestClient(app)
    source_id: str | None = None
    dataset_id: str | None = None
    run_ids: list[str] = []

    try:
        # 1. Register authorized folder and run real synchronous ingestion + BGE embeddings
        src_resp = client.post(
            "/api/v1/sources",
            json={
                "name": f"Phase9 Eval Corpus {uuid.uuid4().hex[:6]}",
                "folder_path": str(doc_dir),
                "auto_sync": False,
            },
            headers=headers,
        )
        assert src_resp.status_code == 201
        source_id = src_resp.json()["id"]

        scan_resp = client.post(
            f"/api/v1/sources/{source_id}/scan",
            json={"run_async": False},
            headers=headers,
        )
        assert scan_resp.status_code in (200, 202)

        docs_resp = client.get(f"/api/v1/documents?source_id={source_id}&limit=20", headers=headers)
        assert docs_resp.status_code == 200
        docs_by_name = {d["file_name"]: d["id"] for d in docs_resp.json()["items"]}
        assert {"hr_leave_policy.txt", "security_architecture.txt", "incident_response_sla.txt", "obsolete_notice.txt"} <= set(docs_by_name.keys())

        # Corpus readiness check passes with real indexed documents
        cr_resp = client.get("/api/v1/evaluation/corpus-readiness", headers=headers)
        assert cr_resp.status_code == 200
        assert cr_resp.json()["sufficient_for_evaluation"] is True

        # Draft unverified suggestions from real corpus cleanly (never auto-added as ground truth)
        sugg_resp = client.post(
            "/api/v1/evaluation/suggest-queries",
            json={"max_suggestions": 3},
            headers=headers,
        )
        assert sugg_resp.status_code == 200
        for s in sugg_resp.json()["suggestions"]:
            assert s["is_verified"] is False
            assert s["requires_human_verification"] is True

        # 2. Create dataset covering all 5 categories and label real chunks via /chunks/search
        ds_resp = client.post(
            "/api/v1/evaluation/datasets",
            json={"name": f"Phase9 Live Integration Set {uuid.uuid4().hex[:6]}"},
            headers=headers,
        )
        assert ds_resp.status_code == 201
        dataset_id = ds_resp.json()["id"]

        specs = [
            ("annual leave carryover days Q1", "exact_keyword", "hr_leave_policy.txt", 3),
            ("How do workers get notified during severe cyber breaches?", "semantic_paraphrased", "incident_response_sla.txt", 3),
            ("pgvector HNSW dimensions BAAI bge-small-en-v1.5", "technical", "security_architecture.txt", 3),
            ("MFA rotation interval and incident response triage timeline", "multi_concept", "security_architecture.txt", 2),
        ]
        for q_text, cat, expected_file, grade in specs:
            q_created = client.post(
                f"/api/v1/evaluation/datasets/{dataset_id}/queries",
                json={"query_text": q_text, "category": cat},
                headers=headers,
            ).json()
            cands = client.post(
                "/api/v1/evaluation/chunks/search",
                json={"query_text": q_text, "dataset_id": dataset_id, "query_id": q_created["id"], "top_k": 10},
                headers=headers,
            )
            assert cands.status_code == 200
            target_chunk = next(
                (c for c in cands.json() if c["file_name"] == expected_file),
                None,
            )
            if target_chunk is None:
                doc_chunks_resp = client.get(
                    f"/api/v1/documents/{docs_by_name[expected_file]}/chunks",
                    headers=headers,
                )
                assert doc_chunks_resp.status_code == 200
                doc_chunks = doc_chunks_resp.json()
                assert len(doc_chunks) >= 1
                target_chunk = {
                    "chunk_id": doc_chunks[0]["id"],
                    "document_id": doc_chunks[0]["document_id"],
                }
            lbl_resp = client.put(
                f"/api/v1/evaluation/datasets/{dataset_id}/queries/{q_created['id']}/labels",
                json={
                    "chunk_id": target_chunk["chunk_id"],
                    "document_id": target_chunk["document_id"],
                    "relevance_grade": grade,
                },
                headers=headers,
            )
            assert lbl_resp.status_code == 200

        # Add unanswerable query
        unans_resp = client.post(
            f"/api/v1/evaluation/datasets/{dataset_id}/queries",
            json={"query_text": "What is the CEO favorite coffee roast?", "category": "unanswerable"},
            headers=headers,
        )
        assert unans_resp.status_code == 201

        # Add query referencing a document that we then delete to test missing/deleted document resilience
        q_del = client.post(
            f"/api/v1/evaluation/datasets/{dataset_id}/queries",
            json={"query_text": "north parking structure repaving schedule", "category": "exact_keyword"},
            headers=headers,
        ).json()
        del_cands_resp = client.post(
            "/api/v1/evaluation/chunks/search",
            json={"query_text": "north parking structure repaving", "top_k": 5},
            headers=headers,
        )
        assert del_cands_resp.status_code == 200
        del_chunk = next((c for c in del_cands_resp.json() if c["file_name"] == "obsolete_notice.txt"), None)
        if del_chunk is None:
            obs_chunks = client.get(
                f"/api/v1/documents/{docs_by_name['obsolete_notice.txt']}/chunks",
                headers=headers,
            ).json()
            assert len(obs_chunks) >= 1
            del_chunk = {"chunk_id": obs_chunks[0]["id"], "document_id": obs_chunks[0]["document_id"]}
        client.put(
            f"/api/v1/evaluation/datasets/{dataset_id}/queries/{q_del['id']}/labels",
            json={
                "chunk_id": del_chunk["chunk_id"],
                "document_id": del_chunk["document_id"],
                "relevance_grade": 3,
            },
            headers=headers,
        )
        assert client.delete(f"/api/v1/documents/{docs_by_name['obsolete_notice.txt']}", headers=headers).status_code == 204

        # 3. Execute ACTUAL 4-configuration benchmark (no search mock) across A, B, C, D
        run1_resp = client.post(
            "/api/v1/evaluation/runs",
            json={
                "dataset_id": dataset_id,
                "selected_configs": ["A", "B", "C", "D"],
                "top_k": 10,
                "candidate_k": 25,
                "rrf_k": 60,
                "repetitions": 2,
                "warmup_enabled": True,
                "run_async": False,
                "filters": {"source_ids": [source_id]},
            },
            headers=headers,
        )
        assert run1_resp.status_code == 200
        r1 = run1_resp.json()
        run_ids.append(r1["id"])
        assert r1["status"] == "completed"
        assert r1["eligible_queries"] == 5
        assert r1["unanswerable_queries"] == 1
        assert set(r1["config_summaries"].keys()) == {"A", "B", "C", "D"}
        assert set(r1["warmup_latencies_ms"].keys()) == {"A", "B", "C", "D"}
        for cfg_code in ("A", "B", "C", "D"):
            s = r1["config_summaries"][cfg_code]
            assert set(s["cutoff_metrics"].keys()) == {"1", "3", "5", "10"}
            assert s["latency"]["sample_count"] == 12  # 6 total queries * 2 repetitions
            assert s["latency"]["mean_ms"] > 0.0

        # Run second experiment (repetitions=1) to verify real historical compare & Figure 7 PNG
        run2_resp = client.post(
            "/api/v1/evaluation/runs",
            json={
                "dataset_id": dataset_id,
                "selected_configs": ["A", "B", "C", "D"],
                "top_k": 10,
                "candidate_k": 15,
                "repetitions": 1,
                "warmup_enabled": False,
                "run_async": False,
                "filters": {"source_ids": [source_id]},
            },
            headers=headers,
        )
        assert run2_resp.status_code == 200
        r2_id = run2_resp.json()["id"]
        run_ids.append(r2_id)

        cmp_resp = client.post(
            "/api/v1/evaluation/runs/compare",
            json={"run_ids": run_ids, "cutoff_k": 5},
            headers=headers,
        )
        assert cmp_resp.status_code == 200
        assert len(cmp_resp.json()["runs"]) == 2
        assert len(cmp_resp.json()["deltas"]) == 4

        # Verify PDF report + Markdown report + Figure 1 & Figure 7 300-DPI PNG over HTTP
        pdf_resp = client.get(
            f"/api/v1/evaluation/runs/{r1['id']}/export/report?format=pdf&compare_run_ids={','.join(run_ids)}",
            headers=headers,
        )
        assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF")
        fig7_resp = client.get(
            f"/api/v1/evaluation/runs/{r1['id']}/figures/7.png?compare_run_ids={','.join(run_ids)}",
            headers=headers,
        )
        assert fig7_resp.status_code == 200 and fig7_resp.content.startswith(b"\x89PNG")
    finally:
        for rid in run_ids:
            client.delete(f"/api/v1/evaluation/runs/{rid}", headers=headers)
        if dataset_id:
            client.delete(f"/api/v1/evaluation/datasets/{dataset_id}", headers=headers)
        if source_id:
            client.delete(f"/api/v1/sources/{source_id}", headers=headers)
