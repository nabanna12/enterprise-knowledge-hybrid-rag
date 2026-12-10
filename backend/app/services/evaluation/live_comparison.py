"""Live Query-Wise Search Comparison service reusing existing retrieval & IR metrics."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
import time
from typing import Any, Protocol
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import AppError, ResourceNotFoundError
from app.models.evaluation import LiveComparisonRelevanceLabel, LiveSearchComparison
from app.models.knowledge import Document, DocumentChunk
from app.services.evaluation.datasets import RELEVANCE_GRADE_LABELS, validate_relevance_grade
from app.services.evaluation.metrics import (
    f1_at_k,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank_at_k,
)
from app.services.evaluation.runner import SearchExecutor
from app.services.retrieval.hybrid import hybrid_search
from app.services.retrieval.models import RetrievalFilters

METHOD_ORDER: tuple[str, ...] = ("keyword", "semantic", "hybrid")

METHOD_METADATA: dict[str, dict[str, Any]] = {
    "keyword": {
        "display_name": "Keyword Search",
        "algorithm_label": "PostgreSQL Full-Text Search (tsvector + websearch_to_tsquery)",
        "default_score_type": "PostgreSQL FTS (ts_rank_cd)",
        "score_scale_note": (
            "Lexical term-frequency rank (ts_rank_cd); scale is unbounded positive floats "
            "and must not be compared directly against cosine similarity or reranker logits."
        ),
        "mode": "keyword",
        "use_reranker": False,
    },
    "semantic": {
        "display_name": "Semantic Search",
        "algorithm_label": "pgvector Dense Cosine Similarity (BAAI/bge-small-en-v1.5)",
        "default_score_type": "pgvector Cosine Similarity",
        "score_scale_note": (
            "Dense vector cosine similarity [-1, 1]; independent of lexical ts_rank_cd or "
            "Cross-Encoder logit scales."
        ),
        "mode": "semantic",
        "use_reranker": False,
    },
    "hybrid": {
        "display_name": "Hybrid Search",
        "algorithm_label": "PostgreSQL FTS + pgvector Semantic + RRF (k={rrf_k}) + Cross-Encoder Reranking",
        "default_score_type": "Cross-Encoder Logit (MiniLM)",
        "score_scale_note": (
            "Unbounded Cross-Encoder logit (plus pre-rerank RRF score); do not compare raw "
            "numbers across algorithms as a common scale."
        ),
        "mode": "hybrid",
        "use_reranker": True,
    },
}


class LiveComparisonStore(Protocol):
    """Persistence contract for query-wise comparison history and labels."""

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
    ) -> "LiveComparisonRecord": ...

    def get_comparison(self, comparison_id: uuid.UUID) -> "LiveComparisonRecord | None": ...

    def list_comparisons(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list["LiveComparisonRecord"]: ...

    def delete_comparison(self, comparison_id: uuid.UUID) -> bool: ...

    def upsert_label(
        self,
        *,
        comparison_id: uuid.UUID,
        chunk_id: uuid.UUID,
        document_id: uuid.UUID,
        relevance_grade: int,
        notes: str | None = None,
    ) -> "LiveComparisonRecord | None": ...

    def delete_label(
        self,
        *,
        comparison_id: uuid.UUID,
        chunk_id: uuid.UUID,
    ) -> "LiveComparisonRecord | None": ...


@dataclass
class LiveComparisonLabelRecord:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    relevance_grade: int
    notes: str | None
    created_at: datetime
    updated_at: datetime


@dataclass
class LiveComparisonRecord:
    id: uuid.UUID
    query_text: str
    top_k: int
    candidate_k: int
    rrf_k: int
    filters_snapshot: dict[str, Any]
    corpus_snapshot: dict[str, Any]
    method_results: dict[str, Any]
    created_at: datetime
    labels: list[LiveComparisonLabelRecord] = field(default_factory=list)


def _filters_to_snapshot(filters: RetrievalFilters | None) -> dict[str, Any]:
    f = filters or RetrievalFilters()
    return {
        "source_ids": [str(s) for s in f.source_ids] if f.source_ids else None,
        "file_extensions": list(f.file_extensions) if f.file_extensions else None,
        "date_from": f.date_from.isoformat() if f.date_from else None,
        "date_to": f.date_to.isoformat() if f.date_to else None,
    }


def _extract_raw_score_and_type(method: str, reranked: bool, hit: Any) -> tuple[float, str]:
    if method == "keyword":
        score = float(hit.keyword_score if hit.keyword_score is not None else hit.final_score)
        return score, "PostgreSQL FTS (ts_rank_cd)"
    if method == "semantic":
        score = float(hit.vector_score if hit.vector_score is not None else hit.final_score)
        return score, "pgvector Cosine Similarity"
    if reranked and hit.rerank_score is not None:
        return float(hit.rerank_score), "Cross-Encoder Logit (MiniLM)"
    return float(hit.rrf_score if hit.rrf_score is not None else hit.final_score), "Reciprocal Rank Fusion (RRF)"


def _compute_single_method_metrics(
    retrieved_ids: Sequence[uuid.UUID],
    grade_map: dict[uuid.UUID, int],
    relevant_set: set[uuid.UUID],
    k: int,
) -> dict[str, Any]:
    p = precision_at_k(retrieved_ids, relevant_set, k)
    r = recall_at_k(retrieved_ids, relevant_set, k)
    f1 = f1_at_k(p, r)
    mrr = reciprocal_rank_at_k(retrieved_ids, relevant_set, k)
    ndcg = ndcg_at_k(retrieved_ids, grade_map, k)
    unique_top = []
    seen: set[uuid.UUID] = set()
    for cid in retrieved_ids:
        if cid not in seen:
            seen.add(cid)
            unique_top.append(cid)
        if len(unique_top) >= k:
            break
    rel_hits = sum(1 for cid in unique_top if cid in relevant_set)
    return {
        "cutoff_k": k,
        "precision": round(p, 6),
        "recall": round(r, 6),
        "f1": round(f1, 6),
        "mrr": round(mrr, 6),
        "ndcg": round(ndcg, 6),
        "relevant_retrieved_count": rel_hits,
        "total_positive_relevant": len(relevant_set),
    }


def build_live_comparison_payload(record: LiveComparisonRecord) -> dict[str, Any]:
    """Assemble method panels, honest single-query metrics, winner logic, and Top-5 matrix."""
    labels_by_chunk: dict[uuid.UUID, LiveComparisonLabelRecord] = {
        lbl.chunk_id: lbl for lbl in record.labels
    }
    grade_map: dict[uuid.UUID, int] = {
        cid: int(lbl.relevance_grade) for cid, lbl in labels_by_chunk.items()
    }
    positive_relevant_set: set[uuid.UUID] = {
        cid for cid, g in grade_map.items() if g >= 1
    }

    labeled_count = len(grade_map)
    positive_count = len(positive_relevant_set)
    evaluation_sufficient = positive_count >= 1

    if evaluation_sufficient:
        sufficiency_reason = (
            f"Computed strictly from {positive_count} positively relevant verified chunk(s) "
            f"out of {labeled_count} judged chunk(s)."
        )
    elif labeled_count > 0:
        sufficiency_reason = (
            f"{labeled_count} chunk(s) labeled as 0 (Not relevant). Label at least 1 relevant "
            "chunk (grade 1, 2, or 3) to compute Precision@5, Recall@5, F1@5, MRR@5, nDCG@5, "
            "and determine a best-performing method."
        )
    else:
        sufficiency_reason = (
            "No human relevance labels saved yet. Assign 0–3 grades to retrieved chunks to compute "
            "Precision@5, Recall@5, F1@5, MRR@5, nDCG@5, and determine the best-performing method."
        )

    methods_out: dict[str, dict[str, Any]] = {}
    unique_chunks: dict[uuid.UUID, dict[str, Any]] = {}
    unique_top5_ids: set[uuid.UUID] = set()

    for m_key in METHOD_ORDER:
        raw_m = dict(record.method_results.get(m_key) or {})
        meta = METHOD_METADATA[m_key]
        raw_hits = list(raw_m.get("hits") or [])
        retrieved_ids: list[uuid.UUID] = []
        enriched_hits: list[dict[str, Any]] = []

        for idx, h in enumerate(raw_hits, start=1):
            cid = uuid.UUID(str(h["chunk_id"]))
            did = uuid.UUID(str(h["document_id"]))
            retrieved_ids.append(cid)
            if idx <= 5:
                unique_top5_ids.add(cid)

            lbl = labels_by_chunk.get(cid)
            rel_grade = int(lbl.relevance_grade) if lbl is not None else None
            rel_name = RELEVANCE_GRADE_LABELS.get(rel_grade) if rel_grade is not None else None

            enriched = {
                "rank": int(h.get("rank", idx)),
                "chunk_id": cid,
                "document_id": did,
                "source_id": uuid.UUID(str(h["source_id"])),
                "file_name": str(h["file_name"]),
                "file_path": str(h["file_path"]),
                "file_extension": str(h.get("file_extension", "")),
                "chunk_index": int(h.get("chunk_index", 0)),
                "page_number": h.get("page_number"),
                "section_heading": h.get("section_heading"),
                "excerpt": str(h.get("excerpt", "")),
                "content": str(h.get("content", h.get("excerpt", ""))),
                "raw_score": float(h.get("raw_score", 0.0)),
                "score_type": str(h.get("score_type") or raw_m.get("score_type") or meta["default_score_type"]),
                "keyword_score": h.get("keyword_score"),
                "vector_score": h.get("vector_score"),
                "rrf_score": h.get("rrf_score"),
                "rerank_score": h.get("rerank_score"),
                "matched_by": list(h.get("matched_by") or []),
                "relevance_grade": rel_grade,
                "relevance_label": rel_name,
            }
            enriched_hits.append(enriched)

            pool_entry = unique_chunks.get(cid)
            if pool_entry is None:
                pool_entry = {
                    "chunk_id": cid,
                    "document_id": did,
                    "file_name": enriched["file_name"],
                    "chunk_index": enriched["chunk_index"],
                    "page_number": enriched["page_number"],
                    "section_heading": enriched["section_heading"],
                    "excerpt": enriched["excerpt"],
                    "content": enriched["content"],
                    "keyword_rank": None,
                    "semantic_rank": None,
                    "hybrid_rank": None,
                    "relevance_grade": rel_grade,
                    "relevance_label": rel_name,
                    "notes": lbl.notes if lbl is not None else None,
                }
                unique_chunks[cid] = pool_entry
            pool_entry[f"{m_key}_rank"] = enriched["rank"]

        m5 = (
            _compute_single_method_metrics(retrieved_ids, grade_map, positive_relevant_set, 5)
            if evaluation_sufficient
            else None
        )
        m10 = (
            _compute_single_method_metrics(retrieved_ids, grade_map, positive_relevant_set, 10)
            if (evaluation_sufficient and record.top_k >= 10)
            else None
        )

        methods_out[m_key] = {
            "method": m_key,
            "display_name": meta["display_name"],
            "algorithm_label": str(meta["algorithm_label"]).format(rrf_k=record.rrf_k),
            "score_type": str(raw_m.get("score_type") or meta["default_score_type"]),
            "score_scale_note": meta["score_scale_note"],
            "reranked": bool(raw_m.get("reranked", False)),
            "latency_ms": float(raw_m.get("latency_ms", 0.0)),
            "retrieval_ms": float(raw_m.get("retrieval_ms", raw_m.get("latency_ms", 0.0))),
            "rerank_ms": float(raw_m.get("rerank_ms", 0.0)),
            "keyword_candidates": int(raw_m.get("keyword_candidates", 0)),
            "semantic_candidates": int(raw_m.get("semantic_candidates", 0)),
            "total_results": len(enriched_hits),
            "hits": enriched_hits,
            "metrics_at_5": m5,
            "metrics_at_10": m10,
        }

    # Side-by-side Top 5 comparison table
    top5_table: list[dict[str, Any]] = []
    for rank_idx in range(1, 6):
        row: dict[str, Any] = {"rank": rank_idx}
        for m_key in METHOD_ORDER:
            hits_list = methods_out[m_key]["hits"]
            hit = hits_list[rank_idx - 1] if (rank_idx - 1) < len(hits_list) else None
            if hit is not None:
                row[m_key] = {
                    "chunk_id": hit["chunk_id"],
                    "document_id": hit["document_id"],
                    "file_name": hit["file_name"],
                    "chunk_index": hit["chunk_index"],
                    "raw_score": hit["raw_score"],
                    "score_type": hit["score_type"],
                    "relevance_grade": hit["relevance_grade"],
                    "relevance_label": hit["relevance_label"],
                    "excerpt": hit["excerpt"],
                }
            else:
                row[m_key] = None
        top5_table.append(row)

    # Sort unique candidates sensibly: Hybrid rank -> Semantic rank -> Keyword rank
    candidates_list = sorted(
        unique_chunks.values(),
        key=lambda c: (
            min(
                r for r in (c["hybrid_rank"], c["semantic_rank"], c["keyword_rank"]) if r is not None
            ),
            0 if c["hybrid_rank"] is not None else 1,
            0 if c["semantic_rank"] is not None else 1,
        ),
    )

    # Positively labeled chunks rank tracking for the Ranking Comparison Chart
    relevant_rank_positions: list[dict[str, Any]] = []
    for cid, grade in sorted(grade_map.items(), key=lambda item: (-item[1], str(item[0]))):
        if grade < 1:
            continue
        pool_item = unique_chunks.get(cid)
        if pool_item is None:
            lbl = labels_by_chunk[cid]
            relevant_rank_positions.append(
                {
                    "chunk_id": cid,
                    "document_id": lbl.document_id,
                    "file_name": "(outside retrieved top-K)",
                    "chunk_index": 0,
                    "relevance_grade": grade,
                    "relevance_label": RELEVANCE_GRADE_LABELS.get(grade, "Relevant"),
                    "excerpt": "",
                    "keyword_rank": None,
                    "semantic_rank": None,
                    "hybrid_rank": None,
                }
            )
        else:
            relevant_rank_positions.append(
                {
                    "chunk_id": cid,
                    "document_id": pool_item["document_id"],
                    "file_name": pool_item["file_name"],
                    "chunk_index": pool_item["chunk_index"],
                    "relevance_grade": grade,
                    "relevance_label": RELEVANCE_GRADE_LABELS.get(grade, "Relevant"),
                    "excerpt": pool_item["excerpt"],
                    "keyword_rank": pool_item["keyword_rank"],
                    "semantic_rank": pool_item["semantic_rank"],
                    "hybrid_rank": pool_item["hybrid_rank"],
                }
            )

    labeled_top5_chunks = sum(1 for cid in unique_top5_ids if cid in grade_map)
    total_unique_top5 = len(unique_top5_ids)
    coverage_warning: str | None = None
    if evaluation_sufficient and labeled_top5_chunks < total_unique_top5:
        coverage_warning = (
            f"Partial judgment coverage: {labeled_top5_chunks} of {total_unique_top5} unique Top-5 "
            "chunks have been labeled. Unlabeled chunks count as non-relevant until graded."
        )

    best_method: str | None = None
    is_tie = False
    tied_methods: list[str] = []
    winner_summary: str | None = None

    if evaluation_sufficient:
        quality_scores: dict[str, tuple[float, float, float, float]] = {}
        for m_key in METHOD_ORDER:
            m5 = methods_out[m_key]["metrics_at_5"] or {}
            quality_scores[m_key] = (
                round(float(m5.get("ndcg", 0.0)), 6),
                round(float(m5.get("mrr", 0.0)), 6),
                round(float(m5.get("f1", 0.0)), 6),
                round(float(m5.get("precision", 0.0)), 6),
            )
        max_tuple = max(quality_scores.values())
        if max_tuple == (0.0, 0.0, 0.0, 0.0):
            tied_methods = []
            winner_summary = (
                "None of the three search methods retrieved a labeled relevant chunk inside the Top 5."
            )
        else:
            tied_methods = [m_key for m_key in METHOD_ORDER if quality_scores[m_key] == max_tuple]
            if len(tied_methods) == 1:
                best_method = tied_methods[0]
                bm = methods_out[best_method]
                bm5 = bm["metrics_at_5"]
                winner_summary = (
                    f"{bm['display_name']} leads on Top-5 ranking quality "
                    f"(nDCG@5={bm5['ndcg']:.3f}, MRR@5={bm5['mrr']:.3f}, F1@5={bm5['f1']:.3f}) "
                    f"in {bm['latency_ms']:.1f} ms."
                )
            else:
                is_tie = True
                tied_names = ", ".join(methods_out[m]["display_name"] for m in tied_methods)
                fastest = min(tied_methods, key=lambda m: methods_out[m]["latency_ms"])
                winner_summary = (
                    f"Quality tie between {tied_names} "
                    f"(nDCG@5={max_tuple[0]:.3f}, MRR@5={max_tuple[1]:.3f}, F1@5={max_tuple[2]:.3f}); "
                    f"lowest retrieval latency among tied methods: "
                    f"{methods_out[fastest]['display_name']} ({methods_out[fastest]['latency_ms']:.1f} ms)."
                )

    return {
        "id": record.id,
        "query_text": record.query_text,
        "top_k": record.top_k,
        "candidate_k": record.candidate_k,
        "rrf_k": record.rrf_k,
        "filters_snapshot": record.filters_snapshot,
        "corpus_snapshot": record.corpus_snapshot,
        "created_at": record.created_at,
        "methods": methods_out,
        "top5_table": top5_table,
        "unique_candidates": candidates_list,
        "relevant_rank_positions": relevant_rank_positions,
        "evaluation": {
            "evaluation_sufficient": evaluation_sufficient,
            "sufficiency_reason": sufficiency_reason,
            "coverage_warning": coverage_warning,
            "labeled_chunks_count": labeled_count,
            "positive_relevant_count": positive_count,
            "total_unique_top5_chunks": total_unique_top5,
            "labeled_top5_chunks": labeled_top5_chunks,
            "best_method": best_method,
            "is_tie": is_tie,
            "tied_methods": tied_methods,
            "winner_summary": winner_summary,
        },
    }


class LiveSearchComparisonService:
    """Orchestrates fair sequential 3-method retrieval comparison & human evaluation."""

    def __init__(
        self,
        *,
        db: Session,
        store: LiveComparisonStore,
        search_executor: SearchExecutor = hybrid_search,
    ) -> None:
        self.db = db
        self.store = store
        self.search_executor = search_executor

    def _collect_corpus_snapshot(self) -> dict[str, Any]:
        settings = get_settings()
        total_docs = int(self.db.execute(select(func.count(Document.id))).scalar_one() or 0)
        total_chunks = int(self.db.execute(select(func.count(DocumentChunk.id))).scalar_one() or 0)
        return {
            "total_documents": total_docs,
            "total_chunks": total_chunks,
            "embedding_model": settings.EMBEDDING_MODEL_NAME,
            "embedding_dimension": settings.EMBEDDING_DIMENSION,
            "reranker_model": settings.RERANKER_MODEL_NAME,
        }

    def execute_comparison(
        self,
        *,
        query: str,
        top_k: int = 5,
        candidate_k: int = 25,
        rrf_k: int = 60,
        filters: RetrievalFilters | None = None,
    ) -> dict[str, Any]:
        """Run Keyword, Semantic, and Hybrid independently on identical query & filters."""
        cleaned = " ".join((query or "").split())
        if not cleaned:
            raise AppError("Search query or heading cannot be empty.")
        if top_k not in (5, 10):
            raise AppError("Live search comparison supports top_k = 5 or 10.")

        method_results: dict[str, Any] = {}
        eff_candidate_k = max(candidate_k, top_k)

        for m_key in METHOD_ORDER:
            meta = METHOD_METADATA[m_key]
            t0_ns = time.perf_counter_ns()
            response = self.search_executor(
                self.db,
                cleaned,
                mode=meta["mode"],
                top_k=top_k,
                candidate_k=eff_candidate_k,
                use_reranker=bool(meta["use_reranker"]),
                rrf_k=rrf_k,
                filters=filters,
            )
            elapsed_ms = round((time.perf_counter_ns() - t0_ns) / 1_000_000.0, 3)

            hits_payload: list[dict[str, Any]] = []
            primary_score_type = meta["default_score_type"]
            for rank_idx, hit in enumerate(response.hits[:top_k], start=1):
                raw_score, hit_score_type = _extract_raw_score_and_type(
                    m_key, bool(response.reranked), hit
                )
                if rank_idx == 1:
                    primary_score_type = hit_score_type
                hits_payload.append(
                    {
                        "rank": rank_idx,
                        "chunk_id": str(hit.chunk_id),
                        "document_id": str(hit.document_id),
                        "source_id": str(hit.source_id),
                        "file_name": hit.file_name,
                        "file_path": hit.file_path,
                        "file_extension": hit.file_extension,
                        "chunk_index": int(hit.chunk_index),
                        "page_number": hit.page_number,
                        "section_heading": hit.section_heading,
                        "excerpt": hit.excerpt(320),
                        "content": hit.content,
                        "raw_score": raw_score,
                        "score_type": hit_score_type,
                        "keyword_score": float(hit.keyword_score) if hit.keyword_score is not None else None,
                        "vector_score": float(hit.vector_score) if hit.vector_score is not None else None,
                        "rrf_score": float(hit.rrf_score) if hit.rrf_score is not None else None,
                        "rerank_score": float(hit.rerank_score) if hit.rerank_score is not None else None,
                        "matched_by": list(hit.matched_by or []),
                    }
                )

            method_results[m_key] = {
                "score_type": primary_score_type,
                "reranked": bool(response.reranked),
                "latency_ms": elapsed_ms,
                "retrieval_ms": float(getattr(response, "retrieval_ms", response.latency_ms)),
                "rerank_ms": float(getattr(response, "rerank_ms", 0.0)),
                "keyword_candidates": int(response.keyword_candidates),
                "semantic_candidates": int(response.semantic_candidates),
                "hits": hits_payload,
            }

        saved = self.store.create_comparison(
            query_text=cleaned,
            top_k=top_k,
            candidate_k=eff_candidate_k,
            rrf_k=rrf_k,
            filters_snapshot=_filters_to_snapshot(filters),
            corpus_snapshot=self._collect_corpus_snapshot(),
            method_results=method_results,
        )
        return build_live_comparison_payload(saved)

    def get_comparison(self, comparison_id: uuid.UUID) -> dict[str, Any]:
        rec = self.store.get_comparison(comparison_id)
        if rec is None:
            raise ResourceNotFoundError(f"Live search comparison '{comparison_id}' not found.")
        return build_live_comparison_payload(rec)

    def list_history(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        rows = self.store.list_comparisons(limit=limit, offset=offset)
        items: list[dict[str, Any]] = []
        for rec in rows:
            payload = build_live_comparison_payload(rec)
            ev = payload["evaluation"]
            ms = payload["methods"]
            items.append(
                {
                    "id": rec.id,
                    "query_text": rec.query_text,
                    "top_k": rec.top_k,
                    "created_at": rec.created_at,
                    "keyword_latency_ms": ms["keyword"]["latency_ms"],
                    "semantic_latency_ms": ms["semantic"]["latency_ms"],
                    "hybrid_latency_ms": ms["hybrid"]["latency_ms"],
                    "keyword_results": ms["keyword"]["total_results"],
                    "semantic_results": ms["semantic"]["total_results"],
                    "hybrid_results": ms["hybrid"]["total_results"],
                    "labeled_chunks_count": ev["labeled_chunks_count"],
                    "positive_relevant_count": ev["positive_relevant_count"],
                    "evaluation_sufficient": ev["evaluation_sufficient"],
                    "best_method": ev["best_method"],
                    "is_tie": ev["is_tie"],
                }
            )
        return items

    def delete_comparison(self, comparison_id: uuid.UUID) -> None:
        if not self.store.delete_comparison(comparison_id):
            raise ResourceNotFoundError(f"Live search comparison '{comparison_id}' not found.")

    def upsert_label(
        self,
        *,
        comparison_id: uuid.UUID,
        chunk_id: uuid.UUID,
        document_id: uuid.UUID,
        relevance_grade: int,
        notes: str | None = None,
    ) -> dict[str, Any]:
        validate_relevance_grade(relevance_grade)
        updated = self.store.upsert_label(
            comparison_id=comparison_id,
            chunk_id=chunk_id,
            document_id=document_id,
            relevance_grade=int(relevance_grade),
            notes=notes,
        )
        if updated is None:
            raise ResourceNotFoundError(f"Live search comparison '{comparison_id}' not found.")
        return build_live_comparison_payload(updated)

    def delete_label(self, *, comparison_id: uuid.UUID, chunk_id: uuid.UUID) -> dict[str, Any]:
        updated = self.store.delete_label(comparison_id=comparison_id, chunk_id=chunk_id)
        if updated is None:
            raise ResourceNotFoundError(f"Live search comparison '{comparison_id}' not found.")
        return build_live_comparison_payload(updated)
