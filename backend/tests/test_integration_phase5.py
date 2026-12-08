"""Actual integration tests for Phase 5 keyword, semantic, RRF, reranking, and filters."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def test_phase5_keyword_semantic_hybrid_rerank_and_filters(tmp_path: Path) -> None:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    folder_a = tmp_path / "source_a"
    folder_a.mkdir()
    folder_b = tmp_path / "source_b"
    folder_b.mkdir()

    # Exact identifier + domain concepts across two sources and two extensions
    (folder_a / "hr_leave.txt").write_text(
        "# Leave Guidelines\n\n"
        "Annual sick time and clinical absence requests require supervisor sign-off "
        "in the internal portal. Policy code X99-BETA governs extended medical rest.",
        encoding="utf-8",
    )
    (folder_a / "architecture.md").write_text(
        "# Vector Indexing\n\n"
        "PostgreSQL stores 384-dimensional embeddings in pgvector with an HNSW cosine index "
        "alongside GIN tsvector columns for lexical search.",
        encoding="utf-8",
    )
    (folder_b / "finance.txt").write_text(
        "# Expense Reimbursement\n\n"
        "Travel receipts over fifty dollars must be submitted before Friday payroll.",
        encoding="utf-8",
    )

    source_a_id: str | None = None
    source_b_id: str | None = None

    with TestClient(app) as client:
        try:
            # 1. Auth required
            assert client.post("/api/v1/search", json={"query": "pgvector"}).status_code == 401

            # 2. Authorize and scan both folders
            resp_a = client.post(
                "/api/v1/sources",
                json={"folder_path": str(folder_a), "name": "Phase 5 Source A"},
                headers=headers,
            )
            assert resp_a.status_code == 201
            source_a_id = resp_a.json()["id"]

            resp_b = client.post(
                "/api/v1/sources",
                json={"folder_path": str(folder_b), "name": "Phase 5 Source B"},
                headers=headers,
            )
            assert resp_b.status_code == 201
            source_b_id = resp_b.json()["id"]

            scan_a = client.post(
                f"/api/v1/sources/{source_a_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            assert scan_a.status_code == 202
            assert scan_a.json()["status"] == "completed"

            scan_b = client.post(
                f"/api/v1/sources/{source_b_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            assert scan_b.status_code == 202
            assert scan_b.json()["status"] == "completed"

            # 3. Keyword FTS search (exact policy code)
            kw_resp = client.post(
                "/api/v1/search",
                json={
                    "query": "X99-BETA",
                    "mode": "keyword",
                    "top_k": 5,
                    "filters": {"source_ids": [source_a_id, source_b_id]},
                },
                headers=headers,
            )
            assert kw_resp.status_code == 200
            kw_data = kw_resp.json()
            assert kw_data["mode"] == "keyword"
            assert kw_data["reranked"] is False
            assert kw_data["total_results"] >= 1
            assert kw_data["results"][0]["file_name"] == "hr_leave.txt"
            assert kw_data["results"][0]["matched_by"] == ["keyword"]
            assert kw_data["results"][0]["keyword_score"] > 0

            # 4. Semantic search (no exact keyword overlap with "clinical absence")
            sem_resp = client.post(
                "/api/v1/search",
                json={
                    "query": "How are employee medical leaves approved?",
                    "mode": "semantic",
                    "top_k": 5,
                    "filters": {"source_ids": [source_a_id, source_b_id]},
                },
                headers=headers,
            )
            assert sem_resp.status_code == 200
            sem_data = sem_resp.json()
            assert sem_data["mode"] == "semantic"
            assert sem_data["reranked"] is False
            assert sem_data["total_results"] >= 1
            assert sem_data["results"][0]["file_name"] == "hr_leave.txt"
            assert sem_data["results"][0]["vector_score"] > 0.3
            assert sem_data["results"][0]["matched_by"] == ["semantic"]

            # 5. Hybrid RRF + Cross-Encoder Reranking
            hyb_resp = client.post(
                "/api/v1/search",
                json={
                    "query": "PostgreSQL pgvector HNSW cosine index",
                    "mode": "hybrid",
                    "top_k": 3,
                    "candidate_k": 15,
                    "use_reranker": True,
                    "filters": {"source_ids": [source_a_id, source_b_id]},
                },
                headers=headers,
            )
            assert hyb_resp.status_code == 200
            hyb_data = hyb_resp.json()
            assert hyb_data["mode"] == "hybrid"
            assert hyb_data["reranked"] is True
            assert hyb_data["keyword_candidates"] >= 1
            assert hyb_data["semantic_candidates"] >= 1
            assert hyb_data["results"][0]["file_name"] == "architecture.md"
            assert hyb_data["results"][0]["rerank_score"] is not None
            assert hyb_data["results"][0]["rrf_score"] > 0

            # 6. Folder filter (Source B only) & file extension filter (.md only)
            src_b_only = client.post(
                "/api/v1/search",
                json={
                    "query": "reimbursement receipts payroll",
                    "mode": "hybrid",
                    "top_k": 5,
                    "use_reranker": False,
                    "filters": {"source_ids": [source_b_id]},
                },
                headers=headers,
            ).json()
            assert src_b_only["total_results"] >= 1
            assert all(r["source_id"] == source_b_id for r in src_b_only["results"])

            md_only = client.get(
                f"/api/v1/search?q=vector&mode=hybrid&source_id={source_a_id}&extension=.md",
                headers=headers,
            )
            assert md_only.status_code == 200
            md_data = md_only.json()
            assert md_data["total_results"] >= 1
            assert all(r["file_extension"] == ".md" for r in md_data["results"])
        finally:
            if source_a_id is not None:
                client.delete(f"/api/v1/sources/{source_a_id}", headers=headers)
            if source_b_id is not None:
                client.delete(f"/api/v1/sources/{source_b_id}", headers=headers)
