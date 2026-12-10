"""Pydantic request/response schemas for Live Query-Wise Search Comparison."""

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field

from app.schemas.search import SearchFiltersSchema

ComparisonMethodKey = Literal["keyword", "semantic", "hybrid"]


class LiveComparisonRunRequest(BaseModel):
    """Execute the exact same query independently across Keyword, Semantic, and Hybrid."""

    query: str = Field(..., min_length=1, max_length=2000)
    top_k: Literal[5, 10] = 5
    candidate_k: int = Field(default=25, ge=5, le=100)
    rrf_k: int = Field(default=60, ge=1, le=200)
    filters: SearchFiltersSchema = Field(default_factory=SearchFiltersSchema)


class LiveComparisonLabelRequest(BaseModel):
    """Assign a verified human relevance judgment (0..3) to a retrieved chunk."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    relevance_grade: int = Field(..., ge=0, le=3)
    notes: str | None = Field(default=None, max_length=1000)


class LiveComparisonHitResponse(BaseModel):
    """Single retrieved chunk inside one method panel with native raw score & relevance status."""

    rank: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_id: uuid.UUID
    file_name: str
    file_path: str
    file_extension: str
    chunk_index: int
    page_number: int | None = None
    section_heading: str | None = None
    excerpt: str
    content: str
    raw_score: float
    score_type: str
    keyword_score: float | None = None
    vector_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    matched_by: list[str] = Field(default_factory=list)
    relevance_grade: int | None = None
    relevance_label: str | None = None


class MethodEvalMetricsResponse(BaseModel):
    """Single-query IR evaluation metrics computed strictly from verified 0..3 labels."""

    cutoff_k: int
    precision: float
    recall: float
    f1: float
    mrr: float
    ndcg: float
    relevant_retrieved_count: int
    total_positive_relevant: int


class LiveComparisonMethodPanelResponse(BaseModel):
    """Independent retrieval results, latency, score semantics, and metrics for one method."""

    method: ComparisonMethodKey
    display_name: str
    algorithm_label: str
    score_type: str
    score_scale_note: str
    reranked: bool
    latency_ms: float
    retrieval_ms: float
    rerank_ms: float
    keyword_candidates: int
    semantic_candidates: int
    total_results: int
    hits: list[LiveComparisonHitResponse]
    metrics_at_5: MethodEvalMetricsResponse | None = None
    metrics_at_10: MethodEvalMetricsResponse | None = None


class Top5SideBySideCellResponse(BaseModel):
    """Cell entry for Rank 1..5 side-by-side comparison table."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_name: str
    chunk_index: int
    raw_score: float
    score_type: str
    relevance_grade: int | None = None
    relevance_label: str | None = None
    excerpt: str


class Top5SideBySideRowResponse(BaseModel):
    """One rank row (#1..#5) comparing Keyword, Semantic, and Hybrid side by side."""

    rank: int
    keyword: Top5SideBySideCellResponse | None = None
    semantic: Top5SideBySideCellResponse | None = None
    hybrid: Top5SideBySideCellResponse | None = None


class UniqueCandidateChunkResponse(BaseModel):
    """Deduplicated retrieved chunk across all 3 methods for single-click 0..3 relevance labeling."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_name: str
    chunk_index: int
    page_number: int | None = None
    section_heading: str | None = None
    excerpt: str
    content: str
    keyword_rank: int | None = None
    semantic_rank: int | None = None
    hybrid_rank: int | None = None
    relevance_grade: int | None = None
    relevance_label: str | None = None
    notes: str | None = None


class RelevantChunkRankPointResponse(BaseModel):
    """Rank positions where a positively labeled chunk (grade >= 1) appears across methods."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_name: str
    chunk_index: int
    relevance_grade: int
    relevance_label: str
    excerpt: str
    keyword_rank: int | None = None
    semantic_rank: int | None = None
    hybrid_rank: int | None = None


class LiveComparisonEvaluationSummaryResponse(BaseModel):
    """Honest sufficiency check, label counts, and winner report (only when data is sufficient)."""

    evaluation_sufficient: bool
    sufficiency_reason: str
    coverage_warning: str | None = None
    labeled_chunks_count: int
    positive_relevant_count: int
    total_unique_top5_chunks: int
    labeled_top5_chunks: int
    best_method: ComparisonMethodKey | None = None
    is_tie: bool = False
    tied_methods: list[ComparisonMethodKey] = Field(default_factory=list)
    winner_summary: str | None = None


class LiveComparisonDetailResponse(BaseModel):
    """Complete query-wise comparison snapshot, metrics, ranking analysis, and unique labeling pool."""

    id: uuid.UUID
    query_text: str
    top_k: int
    candidate_k: int
    rrf_k: int
    filters_snapshot: dict[str, Any] = Field(default_factory=dict)
    corpus_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    methods: dict[ComparisonMethodKey, LiveComparisonMethodPanelResponse]
    top5_table: list[Top5SideBySideRowResponse]
    unique_candidates: list[UniqueCandidateChunkResponse]
    relevant_rank_positions: list[RelevantChunkRankPointResponse]
    evaluation: LiveComparisonEvaluationSummaryResponse


class LiveComparisonHistoryItemResponse(BaseModel):
    """Compact summary row for saved query-wise comparison history."""

    id: uuid.UUID
    query_text: str
    top_k: int
    created_at: datetime
    keyword_latency_ms: float
    semantic_latency_ms: float
    hybrid_latency_ms: float
    keyword_results: int
    semantic_results: int
    hybrid_results: int
    labeled_chunks_count: int
    positive_relevant_count: int
    evaluation_sufficient: bool
    best_method: ComparisonMethodKey | None = None
    is_tie: bool = False
