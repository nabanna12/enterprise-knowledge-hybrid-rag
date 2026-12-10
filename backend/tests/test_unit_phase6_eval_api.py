"""Phase 6 FastAPI endpoint tests for /api/v1/evaluation (auth, validation, runs, compare, exports)."""

from datetime import datetime, timezone
import time
import uuid

from fastapi.testclient import TestClient

from app.api.routes.evaluation import get_eval_search_executor
from app.config import get_settings
from app.main import app
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk


def test_evaluation_api_auth_crud_runs_compare_and_exports(monkeypatch) -> None:
    token = get_settings().LOCAL_API_AUTH_TOKEN
    headers = {"Authorization": f"Bearer {token}"}

    doc_id = uuid.uuid4()
    c_good = uuid.uuid4()
    c_bad = uuid.uuid4()

    def fake_search(db, query, *, mode, top_k, candidate_k, use_reranker, rrf_k, filters, embedder, reranker):
        hit_c = c_good if (mode == "hybrid" and use_reranker) else (c_good if mode == "semantic" else c_bad)
        return RetrievalResponse(
            query=query,
            mode=mode,
            reranked=use_reranker,
            latency_ms=1,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[
                RetrievedChunk(
                    chunk_id=hit_c,
                    document_id=doc_id,
                    source_id=uuid.uuid4(),
                    file_name="eval_doc.pdf",
                    file_path="C:/docs/eval_doc.pdf",
                    file_extension=".pdf",
                    chunk_index=0,
                    content="Annual security policy details MFA rotation.",
                    token_count=8,
                    page_number=1,
                    section_heading="MFA",
                    file_modified_at=datetime.now(timezone.utc),
                    final_score=0.95,
                    matched_by=[mode],
                )
            ],
        )

    app.dependency_overrides[get_eval_search_executor] = lambda: fake_search
    client = TestClient(app)
    created_ds_ids: list[str] = []
    created_run_ids: list[str] = []

    try:
        # 1. Auth enforcement
        assert client.get("/api/v1/evaluation/datasets").status_code == 401
        assert client.post("/api/v1/evaluation/datasets", json={"name": "NoAuth"}).status_code == 401
        assert client.post("/api/v1/evaluation/runs/compare", json={"run_ids": [str(uuid.uuid4()), str(uuid.uuid4())]}).status_code == 401

        # 2. Create dataset, add queries across categories, upsert graded label, export/import
        ds_name = f"Phase6 API Set {uuid.uuid4().hex[:8]}"
        ds_resp = client.post(
            "/api/v1/evaluation/datasets",
            json={"name": ds_name, "description": "API test dataset"},
            headers=headers,
        )
        assert ds_resp.status_code == 201
        ds_id = ds_resp.json()["id"]
        created_ds_ids.append(ds_id)

        q1_resp = client.post(
            f"/api/v1/evaluation/datasets/{ds_id}/queries",
            json={"query_text": "MFA rotation policy", "category": "exact_keyword"},
            headers=headers,
        )
        assert q1_resp.status_code == 201
        q1_id = q1_resp.json()["id"]

        # Reject invalid grade 5 cleanly with 422 Pydantic validation
        bad_lbl = client.put(
            f"/api/v1/evaluation/datasets/{ds_id}/queries/{q1_id}/labels",
            json={"chunk_id": str(c_good), "document_id": str(doc_id), "relevance_grade": 5},
            headers=headers,
        )
        assert bad_lbl.status_code == 422

        lbl_resp = client.put(
            f"/api/v1/evaluation/datasets/{ds_id}/queries/{q1_id}/labels",
            json={"chunk_id": str(c_good), "document_id": str(doc_id), "relevance_grade": 3, "notes": "Exact match"},
            headers=headers,
        )
        assert lbl_resp.status_code == 200
        assert lbl_resp.json()["relevance_label_name"] == "Highly relevant"

        # Add unanswerable query
        q2_resp = client.post(
            f"/api/v1/evaluation/datasets/{ds_id}/queries",
            json={"query_text": "Weather next week", "category": "unanswerable"},
            headers=headers,
        )
        assert q2_resp.status_code == 201

        # Corpus readiness endpoint returns live counts cleanly
        cr_resp = client.get("/api/v1/evaluation/corpus-readiness", headers=headers)
        assert cr_resp.status_code == 200
        assert "indexed_document_count" in cr_resp.json()

        # Import/Export JSON roundtrip
        exp_resp = client.get(f"/api/v1/evaluation/datasets/{ds_id}/export", headers=headers)
        assert exp_resp.status_code == 200
        imp_resp = client.post(
            "/api/v1/evaluation/datasets/import",
            json={"payload": exp_resp.json(), "name_override": f"{ds_name} Copy"},
            headers=headers,
        )
        assert imp_resp.status_code == 201
        created_ds_ids.append(imp_resp.json()["id"])
        assert imp_resp.json()["validation"]["total_queries"] == 2

        # Ensure benchmark endpoints ALWAYS execute deterministically cleanly without mutating live documents
        if not cr_resp.json()["sufficient_for_evaluation"]:
            from app.services.evaluation.datasets import CorpusReadinessReport, EvaluationDatasetService

            monkeypatch.setattr(
                EvaluationDatasetService,
                "assess_corpus_readiness",
                lambda self, db: CorpusReadinessReport(
                    indexed_document_count=2,
                    indexed_chunk_count=6,
                    embedded_chunk_count=6,
                    sufficient_for_evaluation=True,
                    warnings=[],
                ),
            )

        run1 = client.post(
            "/api/v1/evaluation/runs",
            json={
                "dataset_id": ds_id,
                "selected_configs": ["A", "B", "C", "D"],
                "repetitions": 2,
                "warmup_enabled": False,
                "run_async": False,
            },
            headers=headers,
        )
        assert run1.status_code == 200
        r1_id = run1.json()["id"]
        created_run_ids.append(r1_id)
        assert run1.json()["status"] == "completed"
        assert set(run1.json()["config_summaries"].keys()) == {"A", "B", "C", "D"}
        assert run1.json()["config_summaries"]["D"]["cutoff_metrics"]["5"]["mrr"] == 1.0
        assert run1.json()["config_summaries"]["A"]["cutoff_metrics"]["5"]["mrr"] == 0.0

        # Async execution + progress polling + second run for compare
        run2 = client.post(
            "/api/v1/evaluation/runs",
            json={
                "dataset_id": ds_id,
                "selected_configs": ["A", "D"],
                "repetitions": 1,
                "warmup_enabled": False,
                "run_async": True,
            },
            headers=headers,
        )
        assert run2.status_code == 200
        r2_id = run2.json()["id"]
        created_run_ids.append(r2_id)
        for _ in range(40):
            p = client.get(f"/api/v1/evaluation/runs/{r2_id}/progress", headers=headers)
            if p.status_code == 200 and p.json()["status"] in ("completed", "cancelled", "failed"):
                break
            time.sleep(0.1)
        assert p.json()["status"] == "completed"

        # Paginated query results + CSV/JSON exports + historical compare
        res_page = client.get(
            f"/api/v1/evaluation/runs/{r1_id}/results?config_code=D&limit=10&offset=0",
            headers=headers,
        )
        assert res_page.status_code == 200
        assert res_page.json()["total"] == 2

        cmp_resp = client.post(
            "/api/v1/evaluation/runs/compare",
            json={"run_ids": [r1_id, r2_id], "cutoff_k": 5},
            headers=headers,
        )
        assert cmp_resp.status_code == 200
        assert len(cmp_resp.json()["runs"]) == 2
        assert len(cmp_resp.json()["deltas"]) >= 1

        csv_resp = client.get(f"/api/v1/evaluation/runs/{r1_id}/export/csv", headers=headers)
        assert csv_resp.status_code == 200
        assert "aggregate_overall" in csv_resp.text
        assert "query_result" in csv_resp.text

        json_resp = client.get(f"/api/v1/evaluation/runs/{r1_id}/export/json", headers=headers)
        assert json_resp.status_code == 200
        assert json_resp.json()["benchmark_run"]["id"] == r1_id
    finally:
        for rid in created_run_ids:
            client.delete(f"/api/v1/evaluation/runs/{rid}", headers=headers)
        for did in created_ds_ids:
            client.delete(f"/api/v1/evaluation/datasets/{did}", headers=headers)
        app.dependency_overrides.clear()
