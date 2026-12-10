"""Sequential 4-configuration retrieval benchmark runner with warm-up isolation & cancellation."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
from importlib.metadata import PackageNotFoundError, version as pkg_version
import threading
import time
from typing import Any, Literal, Protocol
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import AppError, ResourceNotFoundError
from app.models.knowledge import Document, DocumentChunk, KnowledgeSource
from app.services.embeddings.embedder import get_embedding_service
from app.services.evaluation.datasets import (
    EvaluationDatasetRecord,
    EvaluationDatasetService,
    EvaluationQueryRecord,
)
from app.services.evaluation.metrics import (
    EVALUATION_CUTOFFS,
    BaselineComparisonDelta,
    ConfigurationMetricSummary,
    PairedBootstrapCI,
    QueryEvaluationMetrics,
    aggregate_configuration_metrics,
    compute_baseline_delta,
    deduplicate_chunk_ids,
    evaluate_single_query,
    paired_bootstrap_ci,
    summarize_latencies,
)
from app.services.reranking.reranker import get_reranker_service
from app.services.retrieval.hybrid import (
    EmbedderProtocol,
    RerankerProtocol,
    SearchMode,
    hybrid_search,
)
from app.services.retrieval.models import RetrievalFilters, RetrievalResponse

ConfigCode = Literal["A", "B", "C", "D"]


@dataclass(frozen=True, slots=True)
class BenchmarkConfigSpec:
    """Declarative definition for one retrieval pipeline configuration."""

    code: ConfigCode
    name: str
    search_mode: SearchMode
    use_reranker: bool
    description: str


BENCHMARK_CONFIGURATIONS: dict[ConfigCode, BenchmarkConfigSpec] = {
    "A": BenchmarkConfigSpec(
        code="A",
        name="Keyword Search (PostgreSQL FTS)",
        search_mode="keyword",
        use_reranker=False,
        description="PostgreSQL tsvector GIN index + websearch_to_tsquery + ts_rank_cd.",
    ),
    "B": BenchmarkConfigSpec(
        code="B",
        name="Semantic Search (pgvector Cosine)",
        search_mode="semantic",
        use_reranker=False,
        description="Dense vector cosine similarity via BAAI/bge-small-en-v1.5 embeddings and pgvector HNSW.",
    ),
    "C": BenchmarkConfigSpec(
        code="C",
        name="Hybrid Search (FTS + Semantic + RRF)",
        search_mode="hybrid",
        use_reranker=False,
        description="PostgreSQL FTS + pgvector dense search fused via Reciprocal Rank Fusion (RRF).",
    ),
    "D": BenchmarkConfigSpec(
        code="D",
        name="Hybrid Search (FTS + Semantic + RRF + Reranking)",
        search_mode="hybrid",
        use_reranker=True,
        description="PostgreSQL FTS + pgvector + RRF candidates reranked with CrossEncoder.",
    ),
}

DEFAULT_SELECTED_CONFIGS: tuple[ConfigCode, ...] = ("A", "B", "C", "D")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _get_app_version() -> str:
    try:
        return pkg_version("enterprise-knowledge-ai-backend")
    except PackageNotFoundError:
        return "0.1.0"


def _normalize_config_codes(selected: Sequence[str] | None) -> list[ConfigCode]:
    if not selected:
        return list(DEFAULT_SELECTED_CONFIGS)
    normalized: list[ConfigCode] = []
    for code in selected:
        c = code.strip().upper()
        if c not in BENCHMARK_CONFIGURATIONS:
            raise AppError(
                f"Invalid benchmark configuration code '{code}'. Expected A, B, C, or D."
            )
        typed: ConfigCode = c  # type: ignore[assignment]
        if typed not in normalized:
            normalized.append(typed)
    if not normalized:
        raise AppError("Select at least one benchmark configuration (A, B, C, or D).")
    return normalized


@dataclass(slots=True)
class BenchmarkRetrievedHitSnapshot:
    """Compact ranked hit snapshot stored per (query, config) without duplicating full documents."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_name: str
    chunk_index: int
    page_number: int | None
    rank: int
    score: float
    keyword_score: float | None = None
    vector_score: float | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    matched_by: list[str] = field(default_factory=list)
    relevance_grade: int | None = None
    excerpt: str = ""


@dataclass(slots=True)
class BenchmarkQueryResultRecord:
    """Measured retrieval outcome and IR metrics for one (query, configuration)."""

    id: uuid.UUID
    run_id: uuid.UUID
    query_id: uuid.UUID
    query_code: str
    query_text: str
    category: str
    config_code: ConfigCode
    status: Literal["success", "failed"] = "success"
    error_message: str | None = None
    latency_ms: float = 0.0
    repetition_latencies_ms: list[float] = field(default_factory=list)
    retrieved_hits: list[BenchmarkRetrievedHitSnapshot] = field(default_factory=list)
    metrics: QueryEvaluationMetrics | None = None


@dataclass(slots=True)
class BenchmarkRunProgress:
    """Progress tracking snapshot supporting live polling and cancellation."""

    total_steps: int
    completed_steps: int
    current_config: str | None = None
    current_query_code: str | None = None

    @property
    def percent_complete(self) -> float:
        if self.total_steps <= 0:
            return 100.0
        return round((self.completed_steps / float(self.total_steps)) * 100.0, 1)


@dataclass(slots=True)
class BenchmarkRunRecord:
    """Full reproducible snapshot and results for one retrieval benchmark experiment."""

    id: uuid.UUID
    dataset_id: uuid.UUID
    dataset_name: str
    dataset_version: int
    status: Literal["pending", "running", "completed", "cancelled", "failed"]
    selected_configs: list[ConfigCode]
    config_snapshots: dict[str, dict[str, Any]]
    top_k: int
    candidate_k: int
    rrf_k: int
    repetitions: int
    warmup_enabled: bool
    warmup_latencies_ms: dict[str, float]
    filters_snapshot: dict[str, Any]
    corpus_snapshot: dict[str, Any]
    embedding_model: str
    embedding_dimension: int
    reranker_model: str
    app_version: str
    database_index_info: dict[str, str]
    total_queries: int
    eligible_queries: int
    unanswerable_queries: int
    config_summaries: dict[str, ConfigurationMetricSummary] = field(default_factory=dict)
    baseline_deltas: dict[str, list[BaselineComparisonDelta]] = field(default_factory=dict)
    paired_confidence_intervals: dict[str, list[PairedBootstrapCI]] = field(default_factory=dict)
    query_results: list[BenchmarkQueryResultRecord] = field(default_factory=list)
    progress: BenchmarkRunProgress = field(
        default_factory=lambda: BenchmarkRunProgress(total_steps=0, completed_steps=0)
    )
    errors: list[str] = field(default_factory=list)
    notes: str | None = None
    started_at: datetime = field(default_factory=_utcnow)
    completed_at: datetime | None = None


class BenchmarkStore(Protocol):
    """Persistence contract for benchmark runs (in-memory or SQLAlchemy in Phase 5)."""

    def create(self, run: BenchmarkRunRecord) -> BenchmarkRunRecord: ...
    def save(self, run: BenchmarkRunRecord) -> BenchmarkRunRecord: ...
    def get(self, run_id: uuid.UUID) -> BenchmarkRunRecord | None: ...
    def list_all(self, *, dataset_id: uuid.UUID | None = None) -> list[BenchmarkRunRecord]: ...
    def delete(self, run_id: uuid.UUID) -> bool: ...


class InMemoryBenchmarkStore:
    """Thread-safe in-memory run store for unit tests and pre-migration usage."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[uuid.UUID, BenchmarkRunRecord] = {}

    def create(self, run: BenchmarkRunRecord) -> BenchmarkRunRecord:
        with self._lock:
            self._runs[run.id] = run
            return run

    def save(self, run: BenchmarkRunRecord) -> BenchmarkRunRecord:
        with self._lock:
            self._runs[run.id] = run
            return run

    def get(self, run_id: uuid.UUID) -> BenchmarkRunRecord | None:
        with self._lock:
            return self._runs.get(run_id)

    def list_all(self, *, dataset_id: uuid.UUID | None = None) -> list[BenchmarkRunRecord]:
        with self._lock:
            items = list(self._runs.values())
        if dataset_id is not None:
            items = [r for r in items if r.dataset_id == dataset_id]
        items.sort(key=lambda r: r.started_at, reverse=True)
        return items

    def delete(self, run_id: uuid.UUID) -> bool:
        with self._lock:
            return self._runs.pop(run_id, None) is not None


SearchExecutor = Callable[..., RetrievalResponse]


class RetrievalBenchmarkRunner:
    """Sequential four-configuration retrieval evaluation engine (no LLM generation)."""

    def __init__(
        self,
        *,
        dataset_service: EvaluationDatasetService,
        benchmark_store: BenchmarkStore | None = None,
        search_fn: SearchExecutor | None = None,
    ) -> None:
        self.dataset_service = dataset_service
        self.benchmark_store: BenchmarkStore = benchmark_store or InMemoryBenchmarkStore()
        self._search_fn: SearchExecutor = search_fn or hybrid_search
        self._cancel_lock = threading.Lock()
        self._cancelled_runs: set[uuid.UUID] = set()

    def request_cancel(self, run_id: uuid.UUID) -> None:
        """Signal cooperative cancellation for an active benchmark run."""
        with self._cancel_lock:
            self._cancelled_runs.add(run_id)

    def _is_cancelled(
        self,
        run_id: uuid.UUID,
        external_check: Callable[[], bool] | None,
    ) -> bool:
        if external_check and external_check():
            return True
        with self._cancel_lock:
            return run_id in self._cancelled_runs

    def _build_corpus_snapshot(self, db: Session, dataset_service: EvaluationDatasetService) -> dict[str, Any]:
        readiness = dataset_service.assess_corpus_readiness(db)
        doc_rows = db.execute(
            select(Document.id)
            .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
            .join(DocumentChunk, DocumentChunk.document_id == Document.id)
            .where(KnowledgeSource.is_enabled.is_(True))
            .distinct()
            .order_by(Document.id.asc())
        ).scalars().all()
        doc_ids_str = [str(d) for d in doc_rows]
        collection_hash = hashlib.sha256(",".join(doc_ids_str).encode("utf-8")).hexdigest()[:16]
        return {
            "indexed_document_count": readiness.indexed_document_count,
            "indexed_chunk_count": readiness.indexed_chunk_count,
            "embedded_chunk_count": readiness.embedded_chunk_count,
            "collection_hash": collection_hash,
            "sufficient_for_evaluation": readiness.sufficient_for_evaluation,
            "warnings": readiness.warnings,
        }

    @staticmethod
    def _serialize_filters(filters: RetrievalFilters | None) -> dict[str, Any]:
        if filters is None:
            return {}
        return {
            "source_ids": [str(s) for s in filters.source_ids] if filters.source_ids else None,
            "file_extensions": filters.file_extensions,
            "date_from": filters.date_from.isoformat() if filters.date_from else None,
            "date_to": filters.date_to.isoformat() if filters.date_to else None,
        }

    def run_benchmark(
        self,
        db: Session,
        *,
        dataset_id: uuid.UUID,
        selected_configs: Sequence[str] | None = None,
        top_k: int = 10,
        candidate_k: int = 25,
        rrf_k: int = 60,
        repetitions: int = 3,
        warmup_enabled: bool = True,
        filters: RetrievalFilters | None = None,
        embedder: EmbedderProtocol | None = None,
        reranker: RerankerProtocol | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        progress_callback: Callable[[BenchmarkRunProgress], None] | None = None,
        require_non_empty_corpus: bool = True,
        notes: str | None = None,
        run_id: uuid.UUID | None = None,
    ) -> BenchmarkRunRecord:
        """Execute a deterministic, sequential benchmark comparing selected configurations."""
        configs = _normalize_config_codes(selected_configs)
        if top_k < 1 or top_k > 50:
            raise AppError("top_k must be between 1 and 50 (default 10).")
        if candidate_k < top_k or candidate_k > 100:
            raise AppError("candidate_k must be >= top_k and <= 100.")
        if rrf_k < 1:
            raise AppError("rrf_k must be >= 1.")
        if repetitions < 1 or repetitions > 20:
            raise AppError("repetitions must be between 1 and 20 (default 3).")

        dataset: EvaluationDatasetRecord = self.dataset_service.get_dataset(dataset_id)
        approved_queries: list[EvaluationQueryRecord] = self.dataset_service.list_approved_queries(dataset_id)
        if not approved_queries:
            raise AppError(
                f"Dataset '{dataset.name}' has no human-verified evaluation queries. Verify at least one query before running a benchmark."
            )

        corpus_snapshot = self._build_corpus_snapshot(db, self.dataset_service)
        if require_non_empty_corpus and not corpus_snapshot.get("sufficient_for_evaluation"):
            warnings = "; ".join(corpus_snapshot.get("warnings") or [])
            raise AppError(
                warnings or "Insufficient indexed documents/embeddings to execute retrieval benchmark."
            )

        settings = get_settings()
        needs_embedder = any(BENCHMARK_CONFIGURATIONS[c].search_mode in ("semantic", "hybrid") for c in configs)
        needs_reranker = any(BENCHMARK_CONFIGURATIONS[c].use_reranker for c in configs)

        # Load singletons once before measured iterations so model initialization never pollutes latency.
        resolved_embedder = embedder if embedder is not None else (get_embedding_service() if needs_embedder else None)
        resolved_reranker = reranker if reranker is not None else (get_reranker_service() if needs_reranker else None)

        effective_run_id = run_id or uuid.uuid4()
        total_steps = len(configs) * len(approved_queries)
        cutoffs = [k for k in EVALUATION_CUTOFFS if k <= top_k] or [top_k]

        unanswerable_count = sum(1 for q in approved_queries if q.is_unanswerable)
        eligible_count = sum(
            1
            for q in approved_queries
            if (not q.is_unanswerable) and bool(q.positive_chunk_ids())
        )

        run_record = BenchmarkRunRecord(
            id=effective_run_id,
            dataset_id=dataset.id,
            dataset_name=dataset.name,
            dataset_version=dataset.version,
            status="running",
            selected_configs=configs,
            config_snapshots={
                c: {
                    "code": BENCHMARK_CONFIGURATIONS[c].code,
                    "name": BENCHMARK_CONFIGURATIONS[c].name,
                    "search_mode": BENCHMARK_CONFIGURATIONS[c].search_mode,
                    "use_reranker": BENCHMARK_CONFIGURATIONS[c].use_reranker,
                    "candidate_k": candidate_k,
                    "rrf_k": rrf_k,
                    "top_k": top_k,
                    "description": BENCHMARK_CONFIGURATIONS[c].description,
                }
                for c in configs
            },
            top_k=top_k,
            candidate_k=candidate_k,
            rrf_k=rrf_k,
            repetitions=repetitions,
            warmup_enabled=warmup_enabled,
            warmup_latencies_ms={},
            filters_snapshot=self._serialize_filters(filters),
            corpus_snapshot=corpus_snapshot,
            embedding_model=settings.EMBEDDING_MODEL_NAME,
            embedding_dimension=settings.EMBEDDING_DIMENSION,
            reranker_model=settings.RERANKER_MODEL_NAME if needs_reranker else "disabled",
            app_version=_get_app_version(),
            database_index_info={
                "keyword": "PostgreSQL GIN tsvector + websearch_to_tsquery + ts_rank_cd",
                "semantic": "pgvector HNSW vector_cosine_ops (m=16, ef_construction=64)",
            },
            total_queries=len(approved_queries),
            eligible_queries=eligible_count,
            unanswerable_queries=unanswerable_count,
            progress=BenchmarkRunProgress(
                total_steps=total_steps,
                completed_steps=0,
                current_config=configs[0],
                current_query_code=approved_queries[0].query_code,
            ),
            notes=notes.strip() if notes and notes.strip() else None,
        )
        self.benchmark_store.create(run_record)

        # 1. Warm-up pass (strictly isolated from measured latencies)
        if warmup_enabled and approved_queries:
            warmup_query = approved_queries[0].query_text
            for cfg_code in configs:
                if self._is_cancelled(effective_run_id, is_cancelled):
                    run_record.status = "cancelled"
                    run_record.completed_at = _utcnow()
                    self.benchmark_store.save(run_record)
                    return run_record
                spec = BENCHMARK_CONFIGURATIONS[cfg_code]
                t_w0 = time.perf_counter_ns()
                try:
                    self._search_fn(
                        db,
                        warmup_query,
                        mode=spec.search_mode,
                        top_k=top_k,
                        candidate_k=candidate_k,
                        use_reranker=spec.use_reranker,
                        rrf_k=rrf_k,
                        filters=filters,
                        embedder=resolved_embedder,
                        reranker=resolved_reranker,
                    )
                except Exception as exc:
                    run_record.errors.append(f"Warm-up {cfg_code} error: {exc}")
                run_record.warmup_latencies_ms[cfg_code] = round(
                    (time.perf_counter_ns() - t_w0) / 1_000_000.0,
                    3,
                )

        # 2. Measured evaluation sequentially across Config -> Query -> Repetitions
        completed_steps = 0
        for cfg_code in configs:
            spec = BENCHMARK_CONFIGURATIONS[cfg_code]
            cfg_query_metrics: list[QueryEvaluationMetrics] = []
            cfg_all_rep_latencies: list[float] = []
            cfg_failed = 0

            for q in approved_queries:
                if self._is_cancelled(effective_run_id, is_cancelled):
                    run_record.status = "cancelled"
                    run_record.completed_at = _utcnow()
                    self._finalize_summaries(
                        run_record,
                        configs=configs,
                        cutoffs=cutoffs,
                    )
                    self.benchmark_store.save(run_record)
                    return run_record

                run_record.progress = BenchmarkRunProgress(
                    total_steps=total_steps,
                    completed_steps=completed_steps,
                    current_config=cfg_code,
                    current_query_code=q.query_code,
                )
                if progress_callback is not None:
                    progress_callback(run_record.progress)

                rep_latencies: list[float] = []
                last_response: RetrievalResponse | None = None
                err_msg: str | None = None

                for _rep in range(repetitions):
                    t_ns = time.perf_counter_ns()
                    try:
                        resp = self._search_fn(
                            db,
                            q.query_text,
                            mode=spec.search_mode,
                            top_k=top_k,
                            candidate_k=candidate_k,
                            use_reranker=spec.use_reranker,
                            rrf_k=rrf_k,
                            filters=filters,
                            embedder=resolved_embedder,
                            reranker=resolved_reranker,
                        )
                        elapsed_ms = round((time.perf_counter_ns() - t_ns) / 1_000_000.0, 3)
                        rep_latencies.append(elapsed_ms)
                        last_response = resp
                    except Exception as exc:
                        err_msg = f"{type(exc).__name__}: {exc}"
                        break

                if err_msg is not None or last_response is None:
                    cfg_failed += 1
                    run_record.errors.append(f"[{cfg_code}][{q.query_code}] {err_msg}")
                    run_record.query_results.append(
                        BenchmarkQueryResultRecord(
                            id=uuid.uuid4(),
                            run_id=effective_run_id,
                            query_id=q.id,
                            query_code=q.query_code,
                            query_text=q.query_text,
                            category=q.category,
                            config_code=cfg_code,
                            status="failed",
                            error_message=err_msg,
                            latency_ms=0.0,
                            repetition_latencies_ms=rep_latencies,
                            retrieved_hits=[],
                            metrics=None,
                        )
                    )
                else:
                    mean_q_latency = round(sum(rep_latencies) / float(len(rep_latencies)), 3)
                    cfg_all_rep_latencies.extend(rep_latencies)

                    grade_map = q.relevance_grade_map()
                    raw_chunk_ids = [hit.chunk_id for hit in last_response.hits]
                    q_metrics = evaluate_single_query(
                        query_id=q.id,
                        category=q.category,
                        retrieved_chunk_ids=raw_chunk_ids,
                        relevance_grades=grade_map,
                        latency_ms=mean_q_latency,
                        is_unanswerable=q.is_unanswerable,
                        cutoffs=cutoffs,
                    )
                    cfg_query_metrics.append(q_metrics)

                    seen_hits = set()
                    hit_snapshots: list[BenchmarkRetrievedHitSnapshot] = []
                    rank_counter = 0
                    for hit in last_response.hits:
                        if hit.chunk_id in seen_hits:
                            continue
                        seen_hits.add(hit.chunk_id)
                        rank_counter += 1
                        if rank_counter > top_k:
                            break
                        hit_snapshots.append(
                            BenchmarkRetrievedHitSnapshot(
                                chunk_id=hit.chunk_id,
                                document_id=hit.document_id,
                                file_name=hit.file_name,
                                chunk_index=hit.chunk_index,
                                page_number=hit.page_number,
                                rank=rank_counter,
                                score=float(hit.final_score),
                                keyword_score=hit.keyword_score,
                                vector_score=hit.vector_score,
                                rrf_score=float(hit.rrf_score),
                                rerank_score=hit.rerank_score,
                                matched_by=list(hit.matched_by),
                                relevance_grade=grade_map.get(hit.chunk_id),
                                excerpt=hit.excerpt(240),
                            )
                        )

                    run_record.query_results.append(
                        BenchmarkQueryResultRecord(
                            id=uuid.uuid4(),
                            run_id=effective_run_id,
                            query_id=q.id,
                            query_code=q.query_code,
                            query_text=q.query_text,
                            category=q.category,
                            config_code=cfg_code,
                            status="success",
                            latency_ms=mean_q_latency,
                            repetition_latencies_ms=rep_latencies,
                            retrieved_hits=hit_snapshots,
                            metrics=q_metrics,
                        )
                    )

                completed_steps += 1
                run_record.progress = BenchmarkRunProgress(
                    total_steps=total_steps,
                    completed_steps=completed_steps,
                    current_config=cfg_code,
                    current_query_code=q.query_code,
                )
                if progress_callback is not None:
                    progress_callback(run_record.progress)

            summary = aggregate_configuration_metrics(
                config_code=cfg_code,
                query_metrics=cfg_query_metrics,
                failed_queries=cfg_failed,
                cutoffs=cutoffs,
            )
            if cfg_all_rep_latencies:
                summary.latency = summarize_latencies(cfg_all_rep_latencies)
            run_record.config_summaries[cfg_code] = summary

        self._compute_baselines_and_cis(run_record, cutoffs=cutoffs)
        run_record.status = "completed"
        run_record.completed_at = _utcnow()
        self.benchmark_store.save(run_record)
        return run_record

    def _finalize_summaries(
        self,
        run_record: BenchmarkRunRecord,
        *,
        configs: Sequence[ConfigCode],
        cutoffs: Sequence[int],
    ) -> None:
        for cfg_code in configs:
            if cfg_code in run_record.config_summaries:
                continue
            rows = [r for r in run_record.query_results if r.config_code == cfg_code]
            if not rows:
                continue
            q_metrics = [r.metrics for r in rows if r.metrics is not None]
            rep_lats = [lat for r in rows if r.status == "success" for lat in r.repetition_latencies_ms]
            failed = sum(1 for r in rows if r.status == "failed")
            summary = aggregate_configuration_metrics(
                config_code=cfg_code,
                query_metrics=q_metrics,
                failed_queries=failed,
                cutoffs=cutoffs,
            )
            if rep_lats:
                summary.latency = summarize_latencies(rep_lats)
            run_record.config_summaries[cfg_code] = summary

    @staticmethod
    def _compute_baselines_and_cis(
        run_record: BenchmarkRunRecord,
        *,
        cutoffs: Sequence[int],
    ) -> None:
        summaries = run_record.config_summaries
        deltas: dict[str, list[BaselineComparisonDelta]] = {}
        cis: dict[str, list[PairedBootstrapCI]] = {}

        primary_k = 5 if 5 in cutoffs else cutoffs[-1]
        base_map = [("keyword_baseline_A", "A"), ("semantic_baseline_B", "B")]

        for cand_code in ("B", "C", "D"):
            if cand_code not in summaries:
                continue
            cand_sum = summaries[cand_code]
            cand_deltas: list[BaselineComparisonDelta] = []
            for base_label, base_code in base_map:
                if base_code not in summaries or base_code == cand_code:
                    continue
                base_sum = summaries[base_code]
                for k in cutoffs:
                    if k not in base_sum.cutoff_metrics or k not in cand_sum.cutoff_metrics:
                        continue
                    bm = base_sum.cutoff_metrics[k]
                    cm = cand_sum.cutoff_metrics[k]
                    for m_name in ("precision", "recall", "f1", "mrr", "map", "ndcg"):
                        cand_deltas.append(
                            compute_baseline_delta(
                                baseline_name=base_label,
                                metric_name=m_name,
                                baseline_value=float(getattr(bm, m_name)),
                                candidate_value=float(getattr(cm, m_name)),
                                cutoff_k=k,
                                is_percentage_metric=True,
                            )
                        )
                cand_deltas.append(
                    compute_baseline_delta(
                        baseline_name=base_label,
                        metric_name="mean_latency_ms",
                        baseline_value=base_sum.latency.mean_ms,
                        candidate_value=cand_sum.latency.mean_ms,
                        cutoff_k=None,
                        is_percentage_metric=False,
                    )
                )
            if cand_deltas:
                deltas[cand_code] = cand_deltas

        # Paired bootstrap CIs for eligible paired queries across primary_k
        eligible_by_cfg: dict[str, dict[uuid.UUID, QueryEvaluationMetrics]] = {}
        for cfg_code in summaries:
            eligible_by_cfg[cfg_code] = {
                r.query_id: r.metrics
                for r in run_record.query_results
                if r.config_code == cfg_code
                and r.status == "success"
                and r.metrics is not None
                and r.metrics.eligible_for_ranking_metrics
            }

        for cand_code in ("C", "D"):
            if cand_code not in eligible_by_cfg:
                continue
            cand_cis: list[PairedBootstrapCI] = []
            for base_code in ("A", "B", "C"):
                if base_code not in eligible_by_cfg or base_code == cand_code:
                    continue
                shared_ids = sorted(
                    set(eligible_by_cfg[base_code].keys()) & set(eligible_by_cfg[cand_code].keys()),
                    key=str,
                )
                if not shared_ids:
                    continue
                for m_name, attr in (
                    ("precision", "precision"),
                    ("recall", "recall"),
                    ("mrr", "reciprocal_rank"),
                    ("ndcg", "ndcg"),
                ):
                    b_scores = [
                        float(getattr(eligible_by_cfg[base_code][qid].cutoffs[primary_k], attr))
                        for qid in shared_ids
                    ]
                    c_scores = [
                        float(getattr(eligible_by_cfg[cand_code][qid].cutoffs[primary_k], attr))
                        for qid in shared_ids
                    ]
                    ci = paired_bootstrap_ci(
                        baseline_scores=b_scores,
                        candidate_scores=c_scores,
                        metric_name=f"{cand_code}_vs_{base_code}:{m_name}",
                        cutoff_k=primary_k,
                    )
                    if ci is not None:
                        cand_cis.append(ci)
            if cand_cis:
                cis[cand_code] = cand_cis

        run_record.baseline_deltas = deltas
        run_record.paired_confidence_intervals = cis

    def get_run(self, run_id: uuid.UUID) -> BenchmarkRunRecord:
        run = self.benchmark_store.get(run_id)
        if run is None:
            raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
        return run

    def list_runs(self, *, dataset_id: uuid.UUID | None = None) -> list[BenchmarkRunRecord]:
        return self.benchmark_store.list_all(dataset_id=dataset_id)
