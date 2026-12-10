"""Phase 8 tests for 13-section academic report generation & 300-DPI PNG figures."""

from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

import fitz
from fastapi.testclient import TestClient

from app.api.routes.evaluation import get_eval_search_executor
from app.config import get_settings
from app.main import app
from app.services.evaluation.datasets import (
    CorpusReadinessReport,
    EvaluationDatasetService,
    InMemoryDatasetStore,
)
from app.services.evaluation.report import (
    generate_academic_markdown_report,
    generate_academic_pdf_report,
    render_figure_png,
)
from app.services.evaluation.runner import InMemoryBenchmarkStore, RetrievalBenchmarkRunner
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk


def test_academic_markdown_pdf_and_300dpi_figures_with_honest_regression() -> None:
    ds_svc = EvaluationDatasetService(store=InMemoryDatasetStore())
    ds = ds_svc.create_dataset(name="Report Verification Set")
    doc_id = uuid.uuid4()
    c_rel = uuid.uuid4()
    c_irr = uuid.uuid4()

    q1 = ds_svc.add_query(ds.id, query_text="MFA token policy", category="exact_keyword")
    ds_svc.upsert_relevance_label(ds.id, q1.id, chunk_id=c_rel, document_id=doc_id, relevance_grade=3)
    ds_svc.add_query(ds.id, query_text="Cafeteria menu tomorrow", category="unanswerable")

    def search_sim(db, query, *, mode, top_k, candidate_k, use_reranker, rrf_k, filters, embedder, reranker):
        # Semantic beats Hybrid C deliberately here to verify honest regression reporting
        if mode == "semantic":
            hits = [c_rel]
        elif mode == "hybrid" and not use_reranker:
            hits = [c_irr, c_rel]
        elif mode == "hybrid" and use_reranker:
            hits = [c_rel]
        else:
            hits = [c_irr]
        return RetrievalResponse(
            query=query,
            mode=mode,
            reranked=use_reranker,
            latency_ms=1,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[
                RetrievedChunk(
                    chunk_id=cid,
                    document_id=doc_id,
                    source_id=uuid.uuid4(),
                    file_name="mfa.pdf",
                    file_path="C:/docs/mfa.pdf",
                    file_extension=".pdf",
                    chunk_index=0,
                    content="MFA hardware key policy",
                    token_count=5,
                    page_number=1,
                    section_heading="MFA",
                    file_modified_at=datetime.now(timezone.utc),
                    final_score=0.9,
                    matched_by=[mode],
                )
                for cid in hits
            ],
        )

    fake_db = SimpleNamespace(
        execute=lambda s: SimpleNamespace(scalar_one=lambda: 2, scalars=lambda: SimpleNamespace(all=lambda: [doc_id]))
    )
    runner = RetrievalBenchmarkRunner(
        dataset_service=ds_svc,
        benchmark_store=InMemoryBenchmarkStore(),
        search_fn=search_sim,
    )
    run = runner.run_benchmark(
        fake_db,  # type: ignore[arg-type]
        dataset_id=ds.id,
        selected_configs=["A", "B", "C", "D"],
        repetitions=2,
        warmup_enabled=True,
        embedder=object(),  # type: ignore[arg-type]
        reranker=object(),  # type: ignore[arg-type]
    )

    compare_payload = {
        "cutoff_k": 5,
        "runs": [
            {"id": str(run.id), "dataset_name": run.dataset_name, "dataset_version": 1},
            {"id": str(uuid.uuid4()), "dataset_name": run.dataset_name, "dataset_version": 2},
        ],
        "points": [
            {"run_id": str(run.id), "config_code": "D", "ndcg": 1.0, "mean_latency_ms": 12.0},
        ],
    }

    md = generate_academic_markdown_report(run, cutoff_k=5, compare=compare_payload)
    for section_idx in range(1, 14):
        assert f"## {section_idx}." in md
    assert "Regressions observed" in md
    assert "below the minimum threshold" in md
    assert "ts_rank_cd" in md

    pdf_bytes = generate_academic_pdf_report(run, cutoff_k=5, compare=compare_payload)
    assert pdf_bytes.startswith(b"%PDF")
    parsed_pdf = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        # Text pages + 4 landscape figure pages covering Figures 1-7
        assert len(parsed_pdf) >= 5
    finally:
        parsed_pdf.close()

    for fig_id in ("1", "2", "3", "4", "5", "6", "7"):
        png = render_figure_png(run, fig_id, cutoff_k=5, compare=compare_payload, dpi=300)
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert len(png) > 5000


def test_report_and_png_api_endpoints(monkeypatch) -> None:
    token = get_settings().LOCAL_API_AUTH_TOKEN
    headers = {"Authorization": f"Bearer {token}"}
    doc_id = uuid.uuid4()
    c_rel = uuid.uuid4()

    monkeypatch.setattr(
        EvaluationDatasetService,
        "assess_corpus_readiness",
        lambda self, db: CorpusReadinessReport(2, 6, 6, True, []),
    )

    def fake_search(db, query, *, mode, top_k, candidate_k, use_reranker, rrf_k, filters, embedder, reranker):
        return RetrievalResponse(
            query=query,
            mode=mode,
            reranked=use_reranker,
            latency_ms=1,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=[
                RetrievedChunk(
                    chunk_id=c_rel,
                    document_id=doc_id,
                    source_id=uuid.uuid4(),
                    file_name="sec.pdf",
                    file_path="C:/docs/sec.pdf",
                    file_extension=".pdf",
                    chunk_index=0,
                    content="Security rule",
                    token_count=3,
                    page_number=1,
                    section_heading="Sec",
                    file_modified_at=datetime.now(timezone.utc),
                    final_score=0.9,
                    matched_by=[mode],
                )
            ],
        )

    app.dependency_overrides[get_eval_search_executor] = lambda: fake_search
    client = TestClient(app)
    ds_id = None
    run_id = None
    try:
        ds = client.post(
            "/api/v1/evaluation/datasets",
            json={"name": f"Phase8 Report API {uuid.uuid4().hex[:8]}"},
            headers=headers,
        ).json()
        ds_id = ds["id"]
        q = client.post(
            f"/api/v1/evaluation/datasets/{ds_id}/queries",
            json={"query_text": "Security rule", "category": "exact_keyword"},
            headers=headers,
        ).json()
        client.put(
            f"/api/v1/evaluation/datasets/{ds_id}/queries/{q['id']}/labels",
            json={"chunk_id": str(c_rel), "document_id": str(doc_id), "relevance_grade": 3},
            headers=headers,
        )
        run = client.post(
            "/api/v1/evaluation/runs",
            json={"dataset_id": ds_id, "selected_configs": ["A", "D"], "repetitions": 1, "warmup_enabled": False},
            headers=headers,
        ).json()
        run_id = run["id"]

        pdf_resp = client.get(f"/api/v1/evaluation/runs/{run_id}/export/report?format=pdf", headers=headers)
        assert pdf_resp.status_code == 200
        assert pdf_resp.content.startswith(b"%PDF")

        md_resp = client.get(f"/api/v1/evaluation/runs/{run_id}/export/report?format=markdown", headers=headers)
        assert md_resp.status_code == 200
        assert "## 13. Conclusion" in md_resp.text

        png_resp = client.get(f"/api/v1/evaluation/runs/{run_id}/figures/1.png", headers=headers)
        assert png_resp.status_code == 200
        assert png_resp.content.startswith(b"\x89PNG")
    finally:
        if run_id:
            client.delete(f"/api/v1/evaluation/runs/{run_id}", headers=headers)
        if ds_id:
            client.delete(f"/api/v1/evaluation/datasets/{ds_id}", headers=headers)
        app.dependency_overrides.clear()
