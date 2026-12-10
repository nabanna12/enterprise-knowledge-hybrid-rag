"""Automated unit, API, persistence, and live retrieval tests for Live Search Comparison."""

from datetime import datetime, timezone
import math
from pathlib import Path
from typing import Any
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.live_comparison import get_compare_search_executor
from app.config import get_settings
from app.main import app
from app.services.evaluation.live_comparison import (
    LiveComparisonLabelRecord,
    LiveComparisonRecord,
    LiveSearchComparisonService,
)
from app.services.retrieval.models import RetrievalFilters, RetrievalResponse, RetrievedChunk


class _InMemoryLiveComparisonStore:
    def __init__(self) -> None:
        self.records: dict[uuid.UUID, LiveComparisonRecord] = {}

    def create_comparison(
        self,
        *,
        query_text: str,
        top_k: int,
        candidate_k: int,
        rrf_k: int,
        filters_snapshot: dict[str, Any],
        corpus_snapshot: dict[str, Any],
        method_results: dict[str, Any],
    ) -> LiveComparisonRecord:
        cid = uuid.uuid4()
        rec = LiveComparisonRecord(
            id=cid,
            query_text=query_text,
            top_k=top_k,
            candidate_k=candidate_k,
            rrf_k=rrf_k,
            filters_snapshot=filters_snapshot,
            corpus_snapshot=corpus_snapshot,
            method_results=method_results,
            created_at=datetime.now(timezone.utc),
            labels=[],
        )
        self.records[cid] = rec
        return rec

    def get_comparison(self, comparison_id: uuid.UUID) -> LiveComparisonRecord | None:
        return self.records.get(comparison_id)

    def list_comparisons(self, *, limit: int = 50, offset: int = 0) -> list[LiveComparisonRecord]:
        ordered = sorted(self.records.values(), key=lambda r: r.created_at, reverse=True)
        return ordered[offset : offset + limit]

    def delete_comparison(self, comparison_id: uuid.UUID) -> bool:
        return self.records.pop(comparison_id, None) is not None

    def upsert_label(
        self,
        *,
        comparison_id: uuid.UUID,
        chunk_id: uuid.UUID,
        document_id: uuid.UUID,
        relevance_grade: int,
        notes: str | None = None,
    ) -> LiveComparisonRecord | None:
        rec = self.records.get(comparison_id)
        if rec is None:
            return None
        now = datetime.now(timezone.utc)
        rec.labels = [l for l in rec.labels if l.chunk_id != chunk_id]
        rec.labels.append(
            LiveComparisonLabelRecord(
                chunk_id=chunk_id,
                document_id=document_id,
                relevance_grade=relevance_grade,
                notes=notes,
                created_at=now,
                updated_at=now,
            )
        )
        return rec

    def delete_label(
        self,
        *,
        comparison_id: uuid.UUID,
        chunk_id: uuid.UUID,
    ) -> LiveComparisonRecord | None:
        rec = self.records.get(comparison_id)
        if rec is None:
            return None
        rec.labels = [l for l in rec.labels if l.chunk_id != chunk_id]
        return rec


def _make_hit(
    chunk_id: uuid.UUID,
    doc_id: uuid.UUID,
    source_id: uuid.UUID,
    file_name: str,
    idx: int,
    *,
    keyword_score: float | None = None,
    vector_score: float | None = None,
    rrf_score: float = 0.0,
    rerank_score: float | None = None,
    matched_by: list[str] | None = None,
) -> RetrievedChunk:
    final = (
        rerank_score
        if rerank_score is not None
        else (vector_score if vector_score is not None else (keyword_score or rrf_score))
    )
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=doc_id,
        source_id=source_id,
        file_name=file_name,
        file_path=f"C:/corpus/{file_name}",
        file_extension=Path(file_name).suffix or ".txt",
        chunk_index=idx,
        content=f"Full chunk content {idx} from {file_name}.",
        token_count=18,
        page_number=1,
        section_heading="Policy Section",
        file_modified_at=None,
        keyword_score=keyword_score,
        vector_score=vector_score,
        rrf_score=rrf_score,
        rerank_score=rerank_score,
        final_score=final,
        matched_by=matched_by or [],
    )


def test_fair_execution_native_score_separation_and_insufficient_guard() -> None:
    """Verify identical query/filters across 3 methods, native score types, and zero fabricated metrics."""
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    # Create only dummy session for execute_comparison (override corpus count helper not needed if sqlite tables absent)
    SessionMaker = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    calls: list[dict[str, Any]] = []

    src_id = uuid.uuid4()
    c1, c2, c3, c4 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    d1, d2, d3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    def stub_executor(db, query, *, mode, top_k, candidate_k, use_reranker, rrf_k, filters, **kwargs):
        calls.append(
            {
                "query": query,
                "mode": mode,
                "top_k": top_k,
                "candidate_k": candidate_k,
                "use_reranker": use_reranker,
                "rrf_k": rrf_k,
                "source_ids": filters.source_ids if filters else None,
                "exts": filters.file_extensions if filters else None,
            }
        )
        if mode == "keyword":
            return RetrievalResponse(
                query=query,
                mode="keyword",
                reranked=False,
                latency_ms=5,
                keyword_candidates=2,
                semantic_candidates=0,
                hits=[
                    _make_hit(c1, d1, src_id, "kw_only.txt", 0, keyword_score=0.4123, matched_by=["keyword"]),
                    _make_hit(c2, d2, src_id, "shared.txt", 1, keyword_score=0.2055, matched_by=["keyword"]),
                ],
            )
        if mode == "semantic":
            return RetrievalResponse(
                query=query,
                mode="semantic",
                reranked=False,
                latency_ms=14,
                keyword_candidates=0,
                semantic_candidates=2,
                hits=[
                    _make_hit(c3, d3, src_id, "sem_top.txt", 0, vector_score=0.8842, matched_by=["semantic"]),
                    _make_hit(c2, d2, src_id, "shared.txt", 1, vector_score=0.8115, matched_by=["semantic"]),
                ],
            )
        return RetrievalResponse(
            query=query,
            mode="hybrid",
            reranked=True,
            latency_ms=32,
            retrieval_ms=18,
            rerank_ms=14,
            keyword_candidates=2,
            semantic_candidates=2,
            hits=[
                _make_hit(
                    c2,
                    d2,
                    src_id,
                    "shared.txt",
                    1,
                    keyword_score=0.2055,
                    vector_score=0.8115,
                    rrf_score=0.0325,
                    rerank_score=4.92,
                    matched_by=["keyword", "semantic"],
                ),
                _make_hit(
                    c3,
                    d3,
                    src_id,
                    "sem_top.txt",
                    0,
                    vector_score=0.8842,
                    rrf_score=0.0164,
                    rerank_score=3.15,
                    matched_by=["semantic"],
                ),
                _make_hit(
                    c4,
                    d1,
                    src_id,
                    "kw_only.txt",
                    2,
                    keyword_score=0.11,
                    rrf_score=0.014,
                    rerank_score=-1.25,
                    matched_by=["keyword"],
                ),
            ],
        )

    store = _InMemoryLiveComparisonStore()
    with SessionMaker() as db:
        svc = LiveSearchComparisonService(db=db, store=store, search_executor=stub_executor)
        svc._collect_corpus_snapshot = lambda: {"total_documents": 3, "total_chunks": 4}  # type: ignore[method-assign]
        res = svc.execute_comparison(
            query="  MFA rotation   policy  ",
            top_k=5,
            candidate_k=25,
            rrf_k=60,
            filters=RetrievalFilters(source_ids=[src_id], file_extensions=[".txt"]),
        )

    # All 3 methods ran with identical normalized query, filters, and top_k
    assert len(calls) == 3
    assert [c["mode"] for c in calls] == ["keyword", "semantic", "hybrid"]
    assert all(c["query"] == "MFA rotation policy" for c in calls)
    assert all(c["top_k"] == 5 for c in calls)
    assert all(c["source_ids"] == [src_id] and c["exts"] == [".txt"] for c in calls)
    assert calls[0]["use_reranker"] is False
    assert calls[1]["use_reranker"] is False
    assert calls[2]["use_reranker"] is True

    # Native raw scores remain strictly separated by algorithm
    assert res["methods"]["keyword"]["score_type"] == "PostgreSQL FTS (ts_rank_cd)"
    assert res["methods"]["keyword"]["hits"][0]["raw_score"] == 0.4123
    assert res["methods"]["semantic"]["score_type"] == "pgvector Cosine Similarity"
    assert res["methods"]["semantic"]["hits"][0]["raw_score"] == 0.8842
    assert res["methods"]["hybrid"]["score_type"] == "Cross-Encoder Logit (MiniLM)"
    assert res["methods"]["hybrid"]["hits"][0]["raw_score"] == 4.92
    assert res["methods"]["hybrid"]["hits"][0]["rrf_score"] == 0.0325

    # Prior to labeling: NO fabricated metrics and NO best_method winner
    assert res["evaluation"]["evaluation_sufficient"] is False
    assert res["evaluation"]["best_method"] is None
    for m_key in ("keyword", "semantic", "hybrid"):
        assert res["methods"][m_key]["metrics_at_5"] is None

    # Assigning only grade 0 (Not relevant) MUST still keep evaluation insufficient
    after_zero = svc.upsert_label(
        comparison_id=res["id"],
        chunk_id=c1,
        document_id=d1,
        relevance_grade=0,
    )
    assert after_zero["evaluation"]["evaluation_sufficient"] is False
    assert after_zero["evaluation"]["positive_relevant_count"] == 0
    assert after_zero["evaluation"]["best_method"] is None

    # Labeling c2 as grade 3 and c3 as grade 2 enables exact verified metrics & Hybrid win!
    svc.upsert_label(comparison_id=res["id"], chunk_id=c2, document_id=d2, relevance_grade=3)
    evaluated = svc.upsert_label(comparison_id=res["id"], chunk_id=c3, document_id=d3, relevance_grade=2)

    assert evaluated["evaluation"]["evaluation_sufficient"] is True
    assert evaluated["evaluation"]["positive_relevant_count"] == 2
    assert evaluated["evaluation"]["best_method"] == "hybrid"

    # Hand-verified metrics@5 for Hybrid ([c2(g3), c3(g2), c4(unlabeled)]):
    # P@5 = 2/5 = 0.4, R@5 = 2/2 = 1.0, F1@5 = 0.571429, MRR@5 = 1.0, nDCG@5 = 1.0 (ideal order 3,2!)
    hyb_m5 = evaluated["methods"]["hybrid"]["metrics_at_5"]
    assert hyb_m5["precision"] == 0.4
    assert hyb_m5["recall"] == 1.0
    assert abs(hyb_m5["f1"] - (2 * 0.4 * 1.0 / 1.4)) < 1e-5
    assert hyb_m5["mrr"] == 1.0
    assert abs(hyb_m5["ndcg"] - 1.0) < 1e-5

    # Hand-verified metrics@5 for Keyword ([c1(g0), c2(g3)]):
    # P@5 = 1/5 = 0.2, R@5 = 1/2 = 0.5, MRR@5 = 0.5
    # DCG@5 = (2^3 - 1) / log2(3) = 7 / log2(3); IDCG@5 = 7 / log2(2) + 3 / log2(3)
    kw_m5 = evaluated["methods"]["keyword"]["metrics_at_5"]
    expected_idcg = 7.0 + 3.0 / math.log2(3)
    expected_kw_ndcg = (7.0 / math.log2(3)) / expected_idcg
    assert kw_m5["precision"] == 0.2
    assert kw_m5["recall"] == 0.5
    assert kw_m5["mrr"] == 0.5
    assert abs(kw_m5["ndcg"] - expected_kw_ndcg) < 1e-5

    # Rank tracking positions verified
    rank_by_chunk = {p["chunk_id"]: p for p in evaluated["relevant_rank_positions"]}
    assert rank_by_chunk[c2]["keyword_rank"] == 2
    assert rank_by_chunk[c2]["semantic_rank"] == 2
    assert rank_by_chunk[c2]["hybrid_rank"] == 1
    assert rank_by_chunk[c3]["keyword_rank"] is None
    assert rank_by_chunk[c3]["semantic_rank"] == 1
    assert rank_by_chunk[c3]["hybrid_rank"] == 2


def test_top10_quality_tie_is_reported_honestly() -> None:
    """When methods retrieve identical relevant chunks in identical order, report tie instead of picking arbitrary winner."""
    store = _InMemoryLiveComparisonStore()
    c_rel = uuid.uuid4()
    d_rel = uuid.uuid4()
    src_id = uuid.uuid4()

    def tie_executor(db, query, *, mode, top_k, **kwargs):
        return RetrievalResponse(
            query=query,
            mode=mode,
            reranked=(mode == "hybrid"),
            latency_ms=10,
            keyword_candidates=1 if mode != "semantic" else 0,
            semantic_candidates=1 if mode != "keyword" else 0,
            hits=[_make_hit(c_rel, d_rel, src_id, "doc.txt", 0, keyword_score=0.5, vector_score=0.9, rerank_score=2.0)],
        )

    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    SessionMaker = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    with SessionMaker() as db:
        svc = LiveSearchComparisonService(db=db, store=store, search_executor=tie_executor)
        svc._collect_corpus_snapshot = lambda: {"total_documents": 1, "total_chunks": 1}  # type: ignore[method-assign]
        res = svc.execute_comparison(query="exact tie check", top_k=10)
        updated = svc.upsert_label(
            comparison_id=res["id"],
            chunk_id=c_rel,
            document_id=d_rel,
            relevance_grade=3,
        )

    assert updated["top_k"] == 10
    assert updated["methods"]["hybrid"]["metrics_at_10"] is not None
    assert updated["evaluation"]["evaluation_sufficient"] is True
    assert updated["evaluation"]["is_tie"] is True
    assert updated["evaluation"]["best_method"] is None
    assert set(updated["evaluation"]["tied_methods"]) == {"keyword", "semantic", "hybrid"}


def test_api_routes_and_postgres_persistence_with_mocked_executor() -> None:
    """Exercise /api/v1/search/compare POST, GET history, PUT/DELETE labels, and DELETE against PostgreSQL."""
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}
    c1, c2 = uuid.uuid4(), uuid.uuid4()
    d1 = uuid.uuid4()
    src_id = uuid.uuid4()

    def api_stub_executor(db, query, *, mode, top_k, **kwargs):
        if mode == "keyword":
            hits = [_make_hit(c2, d1, src_id, "hr_policy.txt", 1, keyword_score=0.33, matched_by=["keyword"])]
        elif mode == "semantic":
            hits = [_make_hit(c1, d1, src_id, "hr_policy.txt", 0, vector_score=0.91, matched_by=["semantic"])]
        else:
            hits = [
                _make_hit(c1, d1, src_id, "hr_policy.txt", 0, vector_score=0.91, rrf_score=0.03, rerank_score=5.1, matched_by=["semantic", "keyword"]),
                _make_hit(c2, d1, src_id, "hr_policy.txt", 1, keyword_score=0.33, rrf_score=0.016, rerank_score=1.2, matched_by=["keyword"]),
            ]
        return RetrievalResponse(
            query=query,
            mode=mode,
            reranked=(mode == "hybrid"),
            latency_ms=4,
            keyword_candidates=len(hits) if mode != "semantic" else 0,
            semantic_candidates=len(hits) if mode != "keyword" else 0,
            hits=hits[:top_k],
        )

    app.dependency_overrides[get_compare_search_executor] = lambda: api_stub_executor
    created_id: str | None = None
    try:
        with TestClient(app) as client:
            create_resp = client.post(
                "/api/v1/search/compare",
                json={"query": "leave policy rules", "top_k": 5},
                headers=headers,
            )
            assert create_resp.status_code == 200
            data = create_resp.json()
            created_id = data["id"]
            assert data["evaluation"]["evaluation_sufficient"] is False
            assert len(data["top5_table"]) == 5

            # Label c1 = 3 -> metrics computed & Hybrid/Semantic vs Keyword recorded
            lbl_resp = client.put(
                f"/api/v1/search/compare/{created_id}/labels",
                json={"chunk_id": str(c1), "document_id": str(d1), "relevance_grade": 3},
                headers=headers,
            )
            assert lbl_resp.status_code == 200
            labeled = lbl_resp.json()
            assert labeled["evaluation"]["evaluation_sufficient"] is True
            assert labeled["methods"]["hybrid"]["metrics_at_5"]["mrr"] == 1.0
            assert labeled["methods"]["keyword"]["metrics_at_5"]["mrr"] == 0.0

            # Verify persisted in GET history list & detail endpoint
            hist_resp = client.get("/api/v1/search/compare", headers=headers)
            assert hist_resp.status_code == 200
            hist_item = next((h for h in hist_resp.json() if h["id"] == created_id), None)
            assert hist_item is not None
            assert hist_item["positive_relevant_count"] == 1

            # Delete label returns to insufficient state without fabricating 0 scores
            del_lbl_resp = client.delete(
                f"/api/v1/search/compare/{created_id}/labels/{c1}",
                headers=headers,
            )
            assert del_lbl_resp.status_code == 200
            assert del_lbl_resp.json()["evaluation"]["evaluation_sufficient"] is False
            assert del_lbl_resp.json()["methods"]["hybrid"]["metrics_at_5"] is None
    finally:
        app.dependency_overrides.pop(get_compare_search_executor, None)
        if created_id:
            with TestClient(app) as client:
                client.delete(f"/api/v1/search/compare/{created_id}", headers=headers)


def test_live_search_comparison_with_real_retrieval_pipeline(tmp_path: Path) -> None:
    """Execute actual Keyword FTS, pgvector Semantic, and Hybrid RRF+CrossEncoder on real ingested corpus."""
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    corpus_dir = tmp_path / "live_cmp_corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    unique_tag = f"Zircon94_{uuid.uuid4().hex[:6]}"
    (corpus_dir / "policy_a.txt").write_text(
        f"{unique_tag} Enterprise Backup Retention Policy\n"
        f"Encrypted database snapshots under protocol {unique_tag} must be retained for 45 days.",
        encoding="utf-8",
    )
    (corpus_dir / "policy_b.txt").write_text(
        f"{unique_tag} Cafeteria Menu\nDaily lunch menu includes roasted vegetable soup.",
        encoding="utf-8",
    )

    source_id: str | None = None
    comparison_id: str | None = None

    with TestClient(app) as client:
        try:
            src = client.post(
                "/api/v1/sources",
                json={"folder_path": str(corpus_dir), "name": f"LiveCmp {unique_tag}", "auto_sync": False},
                headers=headers,
            )
            assert src.status_code == 201
            source_id = src.json()["id"]

            scan = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            assert scan.status_code in (200, 202)

            cmp_resp = client.post(
                "/api/v1/search/compare",
                json={
                    "query": f"{unique_tag} encrypted database snapshot retention 45 days",
                    "top_k": 5,
                    "filters": {"source_ids": [source_id]},
                },
                headers=headers,
            )
            assert cmp_resp.status_code == 200
            comp = cmp_resp.json()
            comparison_id = comp["id"]

            for method_key in ("keyword", "semantic", "hybrid"):
                panel = comp["methods"][method_key]
                assert panel["total_results"] >= 1
                assert panel["latency_ms"] >= 0.0
                assert panel["hits"][0]["file_name"] == "policy_a.txt"
                assert panel["metrics_at_5"] is None

            hit = comp["methods"]["hybrid"]["hits"][0]
            lbl = client.put(
                f"/api/v1/search/compare/{comparison_id}/labels",
                json={
                    "chunk_id": hit["chunk_id"],
                    "document_id": hit["document_id"],
                    "relevance_grade": 3,
                },
                headers=headers,
            )
            assert lbl.status_code == 200
            evaluated = lbl.json()
            assert evaluated["evaluation"]["evaluation_sufficient"] is True
            assert evaluated["methods"]["hybrid"]["metrics_at_5"]["ndcg"] == 1.0
        finally:
            if comparison_id:
                client.delete(f"/api/v1/search/compare/{comparison_id}", headers=headers)
            if source_id:
                client.delete(f"/api/v1/sources/{source_id}", headers=headers)
