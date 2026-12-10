"""ORM models for retrieval evaluation datasets, graded labels, and benchmark runs."""

from datetime import datetime
from typing import Any
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class EvaluationDataset(Base):
    """Versioned collection of ground-truth queries for retrieval benchmarking."""

    __tablename__ = "evaluation_datasets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    queries: Mapped[list["EvaluationQuery"]] = relationship(
        back_populates="dataset",
        cascade="all, delete-orphan",
        order_by="EvaluationQuery.query_code.asc()",
    )
    benchmark_runs: Mapped[list["BenchmarkRun"]] = relationship(back_populates="dataset")


class EvaluationQuery(Base):
    """Categorized evaluation query belonging to an EvaluationDataset."""

    __tablename__ = "evaluation_queries"
    __table_args__ = (
        UniqueConstraint("dataset_id", "query_code", name="uq_eval_queries_dataset_code"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evaluation_datasets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    query_code: Mapped[str] = mapped_column(String(32), nullable=False)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    expected_document_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(32), default="human", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    dataset: Mapped["EvaluationDataset"] = relationship(back_populates="queries")
    relevance_labels: Mapped[list["EvaluationRelevanceLabel"]] = relationship(
        back_populates="query",
        cascade="all, delete-orphan",
    )


class EvaluationRelevanceLabel(Base):
    """Human-verified graded relevance judgment (0..3) between query and chunk ID."""

    __tablename__ = "evaluation_relevance_labels"
    __table_args__ = (
        UniqueConstraint("query_id", "chunk_id", name="uq_eval_labels_query_chunk"),
        CheckConstraint("relevance_grade BETWEEN 0 AND 3", name="ck_eval_label_grade_0_3"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    query_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evaluation_queries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Kept without cascading delete on documents/chunks so deleted/reindexed source history remains auditable.
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    chunk_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    relevance_grade: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_by: Mapped[str] = mapped_column(String(64), default="human", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    query: Mapped["EvaluationQuery"] = relationship(back_populates="relevance_labels")


class BenchmarkRun(Base):
    """Experimental run comparing selected retrieval configurations with full provenance."""

    __tablename__ = "benchmark_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evaluation_datasets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    dataset_name: Mapped[str] = mapped_column(String(160), nullable=False)
    dataset_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    selected_configs: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    top_k: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    candidate_k: Mapped[int] = mapped_column(Integer, default=25, nullable=False)
    rrf_k: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    repetitions: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    warmup_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    warmup_latencies_ms: Mapped[dict[str, float]] = mapped_column(JSONB, default=dict, nullable=False)
    filters_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    corpus_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding_dimension: Mapped[int] = mapped_column(Integer, default=384, nullable=False)
    reranker_model: Mapped[str] = mapped_column(String(200), nullable=False)
    app_version: Mapped[str] = mapped_column(String(64), default="0.1.0", nullable=False)
    database_index_info: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    total_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    eligible_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unanswerable_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    baseline_deltas: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    paired_confidence_intervals: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    progress_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    errors: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    dataset: Mapped["EvaluationDataset | None"] = relationship(back_populates="benchmark_runs")
    configurations: Mapped[list["BenchmarkConfiguration"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    query_results: Mapped[list["BenchmarkQueryResult"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    metric_summaries: Mapped[list["BenchmarkMetricSummary"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )


class BenchmarkConfiguration(Base):
    """Immutable snapshot of a configuration (A/B/C/D) executed within a BenchmarkRun."""

    __tablename__ = "benchmark_configurations"
    __table_args__ = (
        UniqueConstraint("run_id", "config_code", name="uq_bench_cfg_run_code"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("benchmark_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    config_code: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    search_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    use_reranker: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    candidate_k: Mapped[int] = mapped_column(Integer, nullable=False)
    rrf_k: Mapped[int] = mapped_column(Integer, nullable=False)
    top_k: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    run: Mapped["BenchmarkRun"] = relationship(back_populates="configurations")
    query_results: Mapped[list["BenchmarkQueryResult"]] = relationship(
        back_populates="configuration",
        cascade="all, delete-orphan",
    )
    metric_summaries: Mapped[list["BenchmarkMetricSummary"]] = relationship(
        back_populates="configuration",
        cascade="all, delete-orphan",
    )


class BenchmarkQueryResult(Base):
    """Per-query, per-configuration retrieval hits snapshot, latency, and IR metrics."""

    __tablename__ = "benchmark_query_results"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("benchmark_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("benchmark_configurations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    query_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evaluation_queries.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    query_code: Mapped[str] = mapped_column(String(32), nullable=False)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    config_code: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="success", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    repetition_latencies_ms: Mapped[list[float]] = mapped_column(JSONB, default=list, nullable=False)
    retrieved_hits: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    metrics_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    run: Mapped["BenchmarkRun"] = relationship(back_populates="query_results")
    configuration: Mapped["BenchmarkConfiguration | None"] = relationship(back_populates="query_results")


class BenchmarkMetricSummary(Base):
    """Aggregated effectiveness and latency summary by configuration, cutoff K, and category."""

    __tablename__ = "benchmark_metric_summaries"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "config_code",
            "cutoff_k",
            "category",
            name="uq_bench_summary_run_cfg_k_cat",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("benchmark_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("benchmark_configurations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    config_code: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    cutoff_k: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), default="__all__", nullable=False, index=True)
    total_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    eligible_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unanswerable_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    zero_relevant_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unanswerable_empty_retrieval_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    precision: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    recall: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    f1: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    mrr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    map: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    ndcg: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    hit_rate: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    success_rate: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latency_sample_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    mean_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    median_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    p95_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    min_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    run: Mapped["BenchmarkRun"] = relationship(back_populates="metric_summaries")
    configuration: Mapped["BenchmarkConfiguration | None"] = relationship(
        back_populates="metric_summaries"
    )


class LiveSearchComparison(Base):
    """Persisted query-wise snapshot comparing Keyword, Semantic, and Hybrid retrieval."""

    __tablename__ = "live_search_comparisons"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    query_text: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    top_k: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    candidate_k: Mapped[int] = mapped_column(Integer, default=25, nullable=False)
    rrf_k: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    filters_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    corpus_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    method_results: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    labels: Mapped[list["LiveComparisonRelevanceLabel"]] = relationship(
        back_populates="comparison",
        cascade="all, delete-orphan",
        order_by="LiveComparisonRelevanceLabel.created_at.asc()",
    )


class LiveComparisonRelevanceLabel(Base):
    """Human-verified graded relevance judgment (0..3) for a live comparison chunk."""

    __tablename__ = "live_comparison_labels"
    __table_args__ = (
        UniqueConstraint("comparison_id", "chunk_id", name="uq_live_cmp_label_chunk"),
        CheckConstraint("relevance_grade BETWEEN 0 AND 3", name="ck_live_cmp_label_grade_0_3"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    comparison_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("live_search_comparisons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    chunk_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    relevance_grade: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    comparison: Mapped["LiveSearchComparison"] = relationship(back_populates="labels")
