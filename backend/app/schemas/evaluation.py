"""Pydantic schemas for retrieval evaluation datasets, labeling, benchmarks, and exports."""

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field

from app.schemas.search import SearchFiltersSchema
from app.services.evaluation.datasets import QueryCategory, QuerySourceType


class CorpusReadinessResponse(BaseModel):
    indexed_document_count: int
    indexed_chunk_count: int
    embedded_chunk_count: int
    sufficient_for_evaluation: bool
    warnings: list[str] = Field(default_factory=list)


class CandidateChunkSearchRequest(BaseModel):
    query_text: str = Field(..., min_length=2, max_length=2000)
    dataset_id: uuid.UUID | None = None
    query_id: uuid.UUID | None = None
    top_k: int = Field(default=12, ge=1, le=30)
    include_semantic: bool = True
    include_full_content: bool = False


class CandidateChunkResponse(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_name: str
    chunk_index: int
    page_number: int | None = None
    section_heading: str | None = None
    excerpt: str
    content: str | None = None
    matched_by: list[str] = Field(default_factory=list)
    existing_grade: int | None = None


class SuggestQueriesRequest(BaseModel):
    max_suggestions: int = Field(default=5, ge=1, le=20)


class SuggestedQueryResponse(BaseModel):
    query_text: str
    category: QueryCategory
    source_document_id: uuid.UUID
    source_chunk_id: uuid.UUID
    file_name: str
    rationale: str
    is_verified: bool = False
    requires_human_verification: bool = True


class SuggestQueriesResponse(BaseModel):
    suggestions: list[SuggestedQueryResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DatasetCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=2000)


class DatasetUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=2000)


class RelevanceLabelUpsertRequest(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    relevance_grade: int = Field(..., ge=0, le=3)
    notes: str | None = Field(default=None, max_length=1000)
    verified_by: str = Field(default="human", min_length=1, max_length=64)


class RelevanceLabelResponse(BaseModel):
    id: uuid.UUID
    query_id: uuid.UUID
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    relevance_grade: int
    relevance_label_name: str
    notes: str | None = None
    verified_by: str
    created_at: datetime
    updated_at: datetime


class QueryCreateRequest(BaseModel):
    query_text: str = Field(..., min_length=2, max_length=2000)
    category: QueryCategory
    expected_document_ids: list[uuid.UUID] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=2000)
    is_verified: bool | None = None
    source: QuerySourceType = "human"
    query_code: str | None = Field(default=None, max_length=32)


class QueryUpdateRequest(BaseModel):
    query_text: str | None = Field(default=None, min_length=2, max_length=2000)
    category: QueryCategory | None = None
    expected_document_ids: list[uuid.UUID] | None = None
    notes: str | None = Field(default=None, max_length=2000)
    is_verified: bool | None = None


class QueryResponse(BaseModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    query_code: str
    query_text: str
    category: QueryCategory
    expected_document_ids: list[uuid.UUID] = Field(default_factory=list)
    relevance_labels: list[RelevanceLabelResponse] = Field(default_factory=list)
    notes: str | None = None
    is_verified: bool
    is_unanswerable: bool
    approved_for_benchmark: bool
    source: QuerySourceType
    created_at: datetime
    updated_at: datetime


class DatasetValidationResponse(BaseModel):
    dataset_id: uuid.UUID
    dataset_version: int
    total_queries: int
    verified_queries: int
    unverified_queries: int
    queries_by_category: dict[str, int] = Field(default_factory=dict)
    queries_missing_positive_labels: list[str] = Field(default_factory=list)
    ready_for_benchmark: bool
    warnings: list[str] = Field(default_factory=list)


class DatasetSummaryResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    version: int
    query_count: int
    verified_query_count: int
    created_at: datetime
    updated_at: datetime


class DatasetDetailResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    version: int
    queries: list[QueryResponse] = Field(default_factory=list)
    validation: DatasetValidationResponse
    created_at: datetime
    updated_at: datetime


class DatasetImportRequest(BaseModel):
    payload: dict[str, Any]
    name_override: str | None = Field(default=None, min_length=2, max_length=160)


class BenchmarkRunCreateRequest(BaseModel):
    dataset_id: uuid.UUID
    selected_configs: list[Literal["A", "B", "C", "D"]] = Field(
        default_factory=lambda: ["A", "B", "C", "D"], min_length=1, max_length=4
    )
    top_k: int = Field(default=10, ge=1, le=50)
    candidate_k: int = Field(default=25, ge=5, le=100)
    rrf_k: int = Field(default=60, ge=1, le=200)
    repetitions: int = Field(default=3, ge=1, le=20)
    warmup_enabled: bool = True
    filters: SearchFiltersSchema = Field(default_factory=SearchFiltersSchema)
    run_async: bool = False
    notes: str | None = Field(default=None, max_length=2000)


class BenchmarkProgressResponse(BaseModel):
    run_id: uuid.UUID
    status: str
    total_steps: int
    completed_steps: int
    percent_complete: float
    current_config: str | None = None
    current_query_code: str | None = None


class CutoffAggregateMetricsResponse(BaseModel):
    k: int
    eligible_queries: int
    precision: float
    recall: float
    f1: float
    mrr: float
    map: float
    ndcg: float
    hit_rate: float
    success_rate: float


class LatencySummaryResponse(BaseModel):
    sample_count: int
    mean_ms: float
    median_ms: float
    p95_ms: float
    min_ms: float
    max_ms: float


class ConfigurationSummaryResponse(BaseModel):
    config_code: str
    name: str
    search_mode: str
    use_reranker: bool
    description: str | None = None
    total_queries: int
    eligible_queries: int
    unanswerable_queries: int
    zero_relevant_queries: int
    unanswerable_empty_retrieval_count: int
    failed_queries: int
    cutoff_metrics: dict[int, CutoffAggregateMetricsResponse] = Field(default_factory=dict)
    latency: LatencySummaryResponse
    category_metrics: dict[str, dict[int, CutoffAggregateMetricsResponse]] = Field(
        default_factory=dict
    )


class BaselineComparisonDeltaResponse(BaseModel):
    baseline_name: str
    metric_name: str
    cutoff_k: int | None = None
    baseline_value: float
    candidate_value: float
    absolute_diff: float
    percentage_point_diff: float | None = None
    relative_pct_change: float | None = None


class PairedBootstrapCIResponse(BaseModel):
    metric_name: str
    cutoff_k: int
    n_queries: int
    n_bootstrap: int
    mean_diff: float
    ci_lower: float
    ci_upper: float
    statistically_significant: bool


class BenchmarkRunListItemResponse(BaseModel):
    id: uuid.UUID
    dataset_id: uuid.UUID | None = None
    dataset_name: str
    dataset_version: int
    status: str
    selected_configs: list[str]
    top_k: int
    repetitions: int
    total_queries: int
    eligible_queries: int
    unanswerable_queries: int
    started_at: datetime
    completed_at: datetime | None = None


class BenchmarkRunsListResponse(BaseModel):
    total: int
    items: list[BenchmarkRunListItemResponse] = Field(default_factory=list)


class BenchmarkRunDetailResponse(BaseModel):
    id: uuid.UUID
    dataset_id: uuid.UUID | None = None
    dataset_name: str
    dataset_version: int
    status: str
    selected_configs: list[str]
    config_snapshots: dict[str, dict[str, Any]] = Field(default_factory=dict)
    top_k: int
    candidate_k: int
    rrf_k: int
    repetitions: int
    warmup_enabled: bool
    warmup_latencies_ms: dict[str, float] = Field(default_factory=dict)
    filters_snapshot: dict[str, Any] = Field(default_factory=dict)
    corpus_snapshot: dict[str, Any] = Field(default_factory=dict)
    embedding_model: str
    embedding_dimension: int
    reranker_model: str
    app_version: str
    database_index_info: dict[str, Any] = Field(default_factory=dict)
    total_queries: int
    eligible_queries: int
    unanswerable_queries: int
    config_summaries: dict[str, ConfigurationSummaryResponse] = Field(default_factory=dict)
    baseline_deltas: dict[str, list[BaselineComparisonDeltaResponse]] = Field(
        default_factory=dict
    )
    paired_confidence_intervals: dict[str, list[PairedBootstrapCIResponse]] = Field(
        default_factory=dict
    )
    progress: BenchmarkProgressResponse
    errors: list[str] = Field(default_factory=list)
    notes: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class BenchmarkRetrievedHitResponse(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_name: str
    chunk_index: int
    page_number: int | None = None
    rank: int
    score: float
    keyword_score: float | None = None
    vector_score: float | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    matched_by: list[str] = Field(default_factory=list)
    relevance_grade: int | None = None
    excerpt: str = ""


class QueryCutoffMetricsResponse(BaseModel):
    k: int
    precision: float
    recall: float
    f1: float
    reciprocal_rank: float
    average_precision: float
    ndcg: float
    hit: float
    success: float
    relevant_retrieved_count: int
    retrieved_count: int


class BenchmarkQueryResultResponse(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    query_id: uuid.UUID | None = None
    query_code: str
    query_text: str
    category: str
    config_code: str
    status: str
    error_message: str | None = None
    latency_ms: float
    repetition_latencies_ms: list[float] = Field(default_factory=list)
    eligible_for_ranking_metrics: bool = False
    is_unanswerable: bool = False
    total_relevant_count: int = 0
    deduplicated_retrieved_count: int = 0
    duplicate_retrieved_count: int = 0
    cutoffs: dict[int, QueryCutoffMetricsResponse] = Field(default_factory=dict)
    retrieved_hits: list[BenchmarkRetrievedHitResponse] = Field(default_factory=list)


class BenchmarkQueryResultsPageResponse(BaseModel):
    run_id: uuid.UUID
    total: int
    limit: int
    offset: int
    items: list[BenchmarkQueryResultResponse] = Field(default_factory=list)


class BenchmarkCompareRequest(BaseModel):
    run_ids: list[uuid.UUID] = Field(..., min_length=2, max_length=10)
    cutoff_k: int = Field(default=5, ge=1, le=50)


class HistoricalRunConfigPointResponse(BaseModel):
    run_id: uuid.UUID
    dataset_name: str
    dataset_version: int
    started_at: datetime
    config_code: str
    config_name: str
    eligible_queries: int
    precision: float
    recall: float
    f1: float
    mrr: float
    map: float
    ndcg: float
    mean_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float


class HistoricalRunDeltaResponse(BaseModel):
    config_code: str
    baseline_run_id: uuid.UUID
    target_run_id: uuid.UUID
    precision_diff: float
    recall_diff: float
    f1_diff: float
    mrr_diff: float
    map_diff: float
    ndcg_diff: float
    mean_latency_ms_diff: float
    p95_latency_ms_diff: float


class BenchmarkCompareResponse(BaseModel):
    cutoff_k: int
    runs: list[BenchmarkRunListItemResponse] = Field(default_factory=list)
    points: list[HistoricalRunConfigPointResponse] = Field(default_factory=list)
    deltas: list[HistoricalRunDeltaResponse] = Field(default_factory=list)
