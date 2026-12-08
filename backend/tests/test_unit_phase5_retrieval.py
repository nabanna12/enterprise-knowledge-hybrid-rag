"""Unit tests for Phase 5 RRF fusion, reranker guards, and retrieval models."""

from datetime import datetime, timezone
import uuid

import pytest

from app.core.exceptions import AppError
from app.services.reranking.reranker import CrossEncoderRerankerService
from app.services.retrieval.hybrid import hybrid_search
from app.services.retrieval.models import RetrievedChunk
from app.services.retrieval.rrf import reciprocal_rank_fusion


def _make_hit(
    *,
    chunk_id: uuid.UUID | None = None,
    content: str = "Sample passage",
    keyword_score: float | None = None,
    vector_score: float | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id or uuid.uuid4(),
        document_id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        file_name="doc.txt",
        file_path="C:\\docs\\doc.txt",
        file_extension=".txt",
        chunk_index=0,
        content=content,
        token_count=10,
        page_number=1,
        section_heading="Overview",
        file_modified_at=datetime.now(timezone.utc),
        keyword_score=keyword_score,
        vector_score=vector_score,
    )


def test_rrf_fuses_deduplicates_and_boosts_dual_hits() -> None:
    shared_id = uuid.uuid4()
    kw_only_id = uuid.uuid4()
    sem_only_id = uuid.uuid4()

    kw_hits = [
        _make_hit(chunk_id=kw_only_id, keyword_score=0.9),
        _make_hit(chunk_id=shared_id, keyword_score=0.7),
    ]
    sem_hits = [
        _make_hit(chunk_id=sem_only_id, vector_score=0.88),
        _make_hit(chunk_id=shared_id, vector_score=0.81),
    ]

    fused = reciprocal_rank_fusion(keyword_hits=kw_hits, semantic_hits=sem_hits, k=60)
    assert len(fused) == 3
    assert fused[0].chunk_id == shared_id
    assert fused[0].matched_by == ["keyword", "semantic"]
    assert fused[0].keyword_rank == 2
    assert fused[0].vector_rank == 2
    assert fused[0].rrf_score == pytest.approx((1 / 62) + (1 / 62), rel=1e-6)
    assert fused[0].keyword_score == 0.7
    assert fused[0].vector_score == 0.81


def test_rrf_rejects_invalid_k() -> None:
    with pytest.raises(ValueError):
        reciprocal_rank_fusion(keyword_hits=[], semantic_hits=[], k=0)


def test_hybrid_search_rejects_blank_query() -> None:
    with pytest.raises(AppError):
        hybrid_search(None, "   ")  # type: ignore[arg-type]


def test_reranker_empty_and_blank_query_guards() -> None:
    svc = CrossEncoderRerankerService(
        model_name="cross-encoder/ms-marco-MiniLM-L-6-v2",
        device="cpu",
    )
    assert svc.rerank("valid query", [], top_k=5) == []
    with pytest.raises(ValueError):
        svc.score_pairs("   ", ["some passage"])


def test_retrieved_chunk_excerpt_collapses_and_truncates() -> None:
    hit = _make_hit(content="Line one.\n\n   Line   two is   moderately long for excerpt testing.")
    ex = hit.excerpt(max_chars=30)
    assert len(ex) <= 30
    assert ex.endswith("...")
    assert "\n" not in ex
