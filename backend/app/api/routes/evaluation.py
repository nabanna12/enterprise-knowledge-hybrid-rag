"""Authenticated REST endpoints for retrieval evaluation datasets, labeling, benchmarks, & exports."""

from collections.abc import Callable
import csv
import io
import json
import threading
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import DbSession, LocalAuthToken
from app.core.exceptions import AppError, ResourceNotFoundError
from app.database import SessionLocal
from app.repositories.evaluation import SqlBenchmarkStore, SqlEvaluationDatasetStore
from app.repositories.operations import AuditLogRepository
from app.schemas.evaluation import (
    BaselineComparisonDeltaResponse,
    BenchmarkCompareRequest,
    BenchmarkCompareResponse,
    BenchmarkProgressResponse,
    BenchmarkQueryResultResponse,
    BenchmarkQueryResultsPageResponse,
    BenchmarkRetrievedHitResponse,
    BenchmarkRunCreateRequest,
    BenchmarkRunDetailResponse,
    BenchmarkRunListItemResponse,
    BenchmarkRunsListResponse,
    CandidateChunkResponse,
    CandidateChunkSearchRequest,
    ConfigurationSummaryResponse,
    CorpusReadinessResponse,
    CutoffAggregateMetricsResponse,
    DatasetCreateRequest,
    DatasetDetailResponse,
    DatasetImportRequest,
    DatasetSummaryResponse,
    DatasetUpdateRequest,
    DatasetValidationResponse,
    HistoricalRunConfigPointResponse,
    HistoricalRunDeltaResponse,
    LatencySummaryResponse,
    PairedBootstrapCIResponse,
    QueryCreateRequest,
    QueryCutoffMetricsResponse,
    QueryResponse,
    QueryUpdateRequest,
    RelevanceLabelResponse,
    RelevanceLabelUpsertRequest,
    SuggestedQueryResponse,
    SuggestQueriesRequest,
    SuggestQueriesResponse,
)
from app.services.evaluation.datasets import (
    RELEVANCE_GRADE_LABELS,
    EvaluationDatasetRecord,
    EvaluationDatasetService,
    EvaluationQueryRecord,
    EvaluationRelevanceLabelRecord,
)
from app.services.evaluation.report import (
    generate_academic_markdown_report,
    generate_academic_pdf_report,
    render_figure_png,
)
from app.services.evaluation.runner import (
    BENCHMARK_CONFIGURATIONS,
    BenchmarkRunProgress,
    BenchmarkRunRecord,
    RetrievalBenchmarkRunner,
    SearchExecutor,
)
from app.services.retrieval.hybrid import hybrid_search
from app.services.retrieval.models import RetrievalFilters

router = APIRouter(prefix="/evaluation", tags=["Retrieval Evaluation"])

_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROGRESS: dict[uuid.UUID, BenchmarkRunProgress] = {}
_ACTIVE_META: dict[uuid.UUID, dict[str, object]] = {}
_CANCEL_FLAGS: dict[uuid.UUID, threading.Event] = {}


def get_eval_search_executor() -> SearchExecutor:
    """FastAPI dependency returning retrieval callable (overridable in automated tests)."""
    return hybrid_search


def get_eval_session_factory() -> Callable[[], Session]:
    """FastAPI dependency returning SQLAlchemy sessionmaker for async benchmark threads."""
    return SessionLocal


def _dataset_service(db: Session) -> EvaluationDatasetService:
    return EvaluationDatasetService(store=SqlEvaluationDatasetStore(db))


def _serialize_label(lbl: EvaluationRelevanceLabelRecord) -> RelevanceLabelResponse:
    return RelevanceLabelResponse(
        id=lbl.id,
        query_id=lbl.query_id,
        document_id=lbl.document_id,
        chunk_id=lbl.chunk_id,
        relevance_grade=int(lbl.relevance_grade),
        relevance_label_name=RELEVANCE_GRADE_LABELS.get(int(lbl.relevance_grade), "Unknown"),
        notes=lbl.notes,
        verified_by=lbl.verified_by,
        created_at=lbl.created_at,
        updated_at=lbl.updated_at,
    )


def _serialize_query(q: EvaluationQueryRecord) -> QueryResponse:
    return QueryResponse(
        id=q.id,
        dataset_id=q.dataset_id,
        query_code=q.query_code,
        query_text=q.query_text,
        category=q.category,
        expected_document_ids=q.expected_document_ids,
        relevance_labels=[_serialize_label(lbl) for lbl in q.relevance_labels],
        notes=q.notes,
        is_verified=q.is_verified,
        is_unanswerable=q.is_unanswerable,
        approved_for_benchmark=q.approved_for_benchmark,
        source=q.source,
        created_at=q.created_at,
        updated_at=q.updated_at,
    )


def _serialize_dataset_summary(ds: EvaluationDatasetRecord) -> DatasetSummaryResponse:
    return DatasetSummaryResponse(
        id=ds.id,
        name=ds.name,
        description=ds.description,
        version=ds.version,
        query_count=len(ds.queries),
        verified_query_count=sum(1 for q in ds.queries if q.is_verified),
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


def _serialize_dataset_detail(
    ds: EvaluationDatasetRecord,
    *,
    svc: EvaluationDatasetService,
    db: Session,
) -> DatasetDetailResponse:
    val = svc.validate_dataset(ds.id, db=db)
    return DatasetDetailResponse(
        id=ds.id,
        name=ds.name,
        description=ds.description,
        version=ds.version,
        queries=[_serialize_query(q) for q in ds.queries],
        validation=DatasetValidationResponse(
            dataset_id=val.dataset_id,
            dataset_version=val.dataset_version,
            total_queries=val.total_queries,
            verified_queries=val.verified_queries,
            unverified_queries=val.unverified_queries,
            queries_by_category=val.queries_by_category,
            queries_missing_positive_labels=val.queries_missing_positive_labels,
            ready_for_benchmark=val.ready_for_benchmark,
            warnings=val.warnings,
        ),
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


def _serialize_run_list_item(run: BenchmarkRunRecord) -> BenchmarkRunListItemResponse:
    return BenchmarkRunListItemResponse(
        id=run.id,
        dataset_id=run.dataset_id if run.dataset_id and run.dataset_id.int != 0 else None,
        dataset_name=run.dataset_name,
        dataset_version=run.dataset_version,
        status=run.status,
        selected_configs=list(run.selected_configs),
        top_k=run.top_k,
        repetitions=run.repetitions,
        total_queries=run.total_queries,
        eligible_queries=run.eligible_queries,
        unanswerable_queries=run.unanswerable_queries,
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


def _serialize_run_detail(run: BenchmarkRunRecord) -> BenchmarkRunDetailResponse:
    cfg_summaries: dict[str, ConfigurationSummaryResponse] = {}
    for cfg_code, s in run.config_summaries.items():
        snap = run.config_snapshots.get(cfg_code) or {}
        spec = BENCHMARK_CONFIGURATIONS.get(cfg_code)  # type: ignore[arg-type]
        cfg_summaries[cfg_code] = ConfigurationSummaryResponse(
            config_code=cfg_code,
            name=str(snap.get("name") or (spec.name if spec else cfg_code)),
            search_mode=str(snap.get("search_mode") or (spec.search_mode if spec else "")),
            use_reranker=bool(snap.get("use_reranker", spec.use_reranker if spec else False)),
            description=snap.get("description") or (spec.description if spec else None),
            total_queries=s.total_queries,
            eligible_queries=s.eligible_queries,
            unanswerable_queries=s.unanswerable_queries,
            zero_relevant_queries=s.zero_relevant_queries,
            unanswerable_empty_retrieval_count=s.unanswerable_empty_retrieval_count,
            failed_queries=s.failed_queries,
            cutoff_metrics={
                k: CutoffAggregateMetricsResponse(
                    k=cm.k,
                    eligible_queries=cm.eligible_queries,
                    precision=cm.precision,
                    recall=cm.recall,
                    f1=cm.f1,
                    mrr=cm.mrr,
                    map=cm.map,
                    ndcg=cm.ndcg,
                    hit_rate=cm.hit_rate,
                    success_rate=cm.success_rate,
                )
                for k, cm in s.cutoff_metrics.items()
            },
            latency=LatencySummaryResponse(
                sample_count=s.latency.sample_count,
                mean_ms=s.latency.mean_ms,
                median_ms=s.latency.median_ms,
                p95_ms=s.latency.p95_ms,
                min_ms=s.latency.min_ms,
                max_ms=s.latency.max_ms,
            ),
            category_metrics={
                cat: {
                    k: CutoffAggregateMetricsResponse(
                        k=cm.k,
                        eligible_queries=cm.eligible_queries,
                        precision=cm.precision,
                        recall=cm.recall,
                        f1=cm.f1,
                        mrr=cm.mrr,
                        map=cm.map,
                        ndcg=cm.ndcg,
                        hit_rate=cm.hit_rate,
                        success_rate=cm.success_rate,
                    )
                    for k, cm in cat_cutoffs.items()
                }
                for cat, cat_cutoffs in s.category_metrics.items()
            },
        )

    deltas_out = {
        cfg_code: [
            BaselineComparisonDeltaResponse(
                baseline_name=d.baseline_name,
                metric_name=d.metric_name,
                cutoff_k=d.cutoff_k,
                baseline_value=d.baseline_value,
                candidate_value=d.candidate_value,
                absolute_diff=d.absolute_diff,
                percentage_point_diff=d.percentage_point_diff,
                relative_pct_change=d.relative_pct_change,
            )
            for d in items
        ]
        for cfg_code, items in run.baseline_deltas.items()
    }

    cis_out = {
        cfg_code: [
            PairedBootstrapCIResponse(
                metric_name=c.metric_name,
                cutoff_k=c.cutoff_k,
                n_queries=c.n_queries,
                n_bootstrap=c.n_bootstrap,
                mean_diff=c.mean_diff,
                ci_lower=c.ci_lower,
                ci_upper=c.ci_upper,
                statistically_significant=c.statistically_significant,
            )
            for c in items
        ]
        for cfg_code, items in run.paired_confidence_intervals.items()
    }

    return BenchmarkRunDetailResponse(
        id=run.id,
        dataset_id=run.dataset_id if run.dataset_id and run.dataset_id.int != 0 else None,
        dataset_name=run.dataset_name,
        dataset_version=run.dataset_version,
        status=run.status,
        selected_configs=list(run.selected_configs),
        config_snapshots=run.config_snapshots,
        top_k=run.top_k,
        candidate_k=run.candidate_k,
        rrf_k=run.rrf_k,
        repetitions=run.repetitions,
        warmup_enabled=run.warmup_enabled,
        warmup_latencies_ms=run.warmup_latencies_ms,
        filters_snapshot=run.filters_snapshot,
        corpus_snapshot=run.corpus_snapshot,
        embedding_model=run.embedding_model,
        embedding_dimension=run.embedding_dimension,
        reranker_model=run.reranker_model,
        app_version=run.app_version,
        database_index_info=run.database_index_info,
        total_queries=run.total_queries,
        eligible_queries=run.eligible_queries,
        unanswerable_queries=run.unanswerable_queries,
        config_summaries=cfg_summaries,
        baseline_deltas=deltas_out,
        paired_confidence_intervals=cis_out,
        progress=BenchmarkProgressResponse(
            run_id=run.id,
            status=run.status,
            total_steps=run.progress.total_steps,
            completed_steps=run.progress.completed_steps,
            percent_complete=run.progress.percent_complete,
            current_config=run.progress.current_config,
            current_query_code=run.progress.current_query_code,
        ),
        errors=run.errors,
        notes=run.notes,
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


# ---------------------------------------------------------------------------
# Corpus Readiness, Chunk Labeling Helper & Unverified Question Suggestions
# ---------------------------------------------------------------------------


@router.get("/corpus-readiness", response_model=CorpusReadinessResponse)
def get_corpus_readiness(
    db: DbSession,
    _: LocalAuthToken,
) -> CorpusReadinessResponse:
    report = _dataset_service(db).assess_corpus_readiness(db)
    return CorpusReadinessResponse(
        indexed_document_count=report.indexed_document_count,
        indexed_chunk_count=report.indexed_chunk_count,
        embedded_chunk_count=report.embedded_chunk_count,
        sufficient_for_evaluation=report.sufficient_for_evaluation,
        warnings=report.warnings,
    )


@router.post("/chunks/search", response_model=list[CandidateChunkResponse])
def search_candidate_chunks_for_labeling(
    payload: CandidateChunkSearchRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> list[CandidateChunkResponse]:
    """Retrieve candidate chunks so a human reviewer can assign 0..3 relevance labels."""
    hits = _dataset_service(db).find_candidate_chunks_for_labeling(
        db,
        query_text=payload.query_text,
        dataset_id=payload.dataset_id,
        query_id=payload.query_id,
        top_k=payload.top_k,
        include_semantic=payload.include_semantic,
    )
    return [
        CandidateChunkResponse(
            chunk_id=h.chunk_id,
            document_id=h.document_id,
            file_name=h.file_name,
            chunk_index=h.chunk_index,
            page_number=h.page_number,
            section_heading=h.section_heading,
            excerpt=h.excerpt,
            content=h.content if payload.include_full_content else None,
            matched_by=h.matched_by,
            existing_grade=int(h.existing_grade) if h.existing_grade is not None else None,
        )
        for h in hits
    ]


@router.post("/suggest-queries", response_model=SuggestQueriesResponse)
def suggest_evaluation_queries(
    payload: SuggestQueriesRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> SuggestQueriesResponse:
    """Draft unverified candidate questions from real indexed chunks (never pre-verified)."""
    suggestions, warnings = _dataset_service(db).suggest_candidate_queries(
        db,
        max_suggestions=payload.max_suggestions,
    )
    return SuggestQueriesResponse(
        suggestions=[
            SuggestedQueryResponse(
                query_text=s.query_text,
                category=s.category,
                source_document_id=s.source_document_id,
                source_chunk_id=s.source_chunk_id,
                file_name=s.file_name,
                rationale=s.rationale,
                is_verified=False,
                requires_human_verification=True,
            )
            for s in suggestions
        ],
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Evaluation Datasets, Queries & Graded Labels
# ---------------------------------------------------------------------------


@router.post("/datasets", response_model=DatasetDetailResponse, status_code=status.HTTP_201_CREATED)
def create_evaluation_dataset(
    payload: DatasetCreateRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> DatasetDetailResponse:
    svc = _dataset_service(db)
    ds = svc.create_dataset(name=payload.name, description=payload.description)
    AuditLogRepository(db).record(
        action="evaluation.dataset_created",
        resource_type="evaluation_dataset",
        resource_id=str(ds.id),
        details={"name": ds.name},
    )
    return _serialize_dataset_detail(ds, svc=svc, db=db)


@router.get("/datasets", response_model=list[DatasetSummaryResponse])
def list_evaluation_datasets(
    db: DbSession,
    _: LocalAuthToken,
) -> list[DatasetSummaryResponse]:
    datasets = _dataset_service(db).list_datasets()
    return [_serialize_dataset_summary(ds) for ds in datasets]


@router.post("/datasets/import", response_model=DatasetDetailResponse, status_code=status.HTTP_201_CREATED)
def import_evaluation_dataset(
    payload: DatasetImportRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> DatasetDetailResponse:
    svc = _dataset_service(db)
    ds = svc.import_dataset_json(payload.payload, name_override=payload.name_override)
    AuditLogRepository(db).record(
        action="evaluation.dataset_imported",
        resource_type="evaluation_dataset",
        resource_id=str(ds.id),
        details={"name": ds.name, "queries": len(ds.queries)},
    )
    return _serialize_dataset_detail(ds, svc=svc, db=db)


@router.get("/datasets/{dataset_id}", response_model=DatasetDetailResponse)
def get_evaluation_dataset(
    dataset_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> DatasetDetailResponse:
    svc = _dataset_service(db)
    ds = svc.get_dataset(dataset_id)
    return _serialize_dataset_detail(ds, svc=svc, db=db)


@router.patch("/datasets/{dataset_id}", response_model=DatasetDetailResponse)
def update_evaluation_dataset(
    dataset_id: uuid.UUID,
    payload: DatasetUpdateRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> DatasetDetailResponse:
    svc = _dataset_service(db)
    ds = svc.update_dataset(dataset_id, name=payload.name, description=payload.description)
    return _serialize_dataset_detail(ds, svc=svc, db=db)


@router.delete("/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_evaluation_dataset(
    dataset_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> Response:
    _dataset_service(db).delete_dataset(dataset_id)
    AuditLogRepository(db).record(
        action="evaluation.dataset_deleted",
        resource_type="evaluation_dataset",
        resource_id=str(dataset_id),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/datasets/{dataset_id}/export")
def export_evaluation_dataset(
    dataset_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> Response:
    payload = _dataset_service(db).export_dataset_json(dataset_id)
    content = json.dumps(payload, indent=2)
    return Response(
        content=content,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="evaluation-dataset-{dataset_id}.json"'
        },
    )


@router.post("/datasets/{dataset_id}/queries", response_model=QueryResponse, status_code=status.HTTP_201_CREATED)
def add_evaluation_query(
    dataset_id: uuid.UUID,
    payload: QueryCreateRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> QueryResponse:
    q = _dataset_service(db).add_query(
        dataset_id,
        query_text=payload.query_text,
        category=payload.category,
        expected_document_ids=payload.expected_document_ids,
        notes=payload.notes,
        is_verified=payload.is_verified,
        source=payload.source,
        query_code=payload.query_code,
    )
    return _serialize_query(q)


@router.patch("/datasets/{dataset_id}/queries/{query_id}", response_model=QueryResponse)
def update_evaluation_query(
    dataset_id: uuid.UUID,
    query_id: uuid.UUID,
    payload: QueryUpdateRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> QueryResponse:
    q = _dataset_service(db).update_query(
        dataset_id,
        query_id,
        query_text=payload.query_text,
        category=payload.category,
        expected_document_ids=payload.expected_document_ids,
        notes=payload.notes,
        is_verified=payload.is_verified,
    )
    return _serialize_query(q)


@router.delete("/datasets/{dataset_id}/queries/{query_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_evaluation_query(
    dataset_id: uuid.UUID,
    query_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> Response:
    _dataset_service(db).delete_query(dataset_id, query_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/datasets/{dataset_id}/queries/{query_id}/labels", response_model=RelevanceLabelResponse)
def upsert_query_relevance_label(
    dataset_id: uuid.UUID,
    query_id: uuid.UUID,
    payload: RelevanceLabelUpsertRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> RelevanceLabelResponse:
    lbl = _dataset_service(db).upsert_relevance_label(
        dataset_id,
        query_id,
        chunk_id=payload.chunk_id,
        document_id=payload.document_id,
        relevance_grade=payload.relevance_grade,
        notes=payload.notes,
        verified_by=payload.verified_by,
    )
    return _serialize_label(lbl)


@router.delete(
    "/datasets/{dataset_id}/queries/{query_id}/labels/{chunk_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_query_relevance_label(
    dataset_id: uuid.UUID,
    query_id: uuid.UUID,
    chunk_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> Response:
    _dataset_service(db).delete_relevance_label(dataset_id, query_id, chunk_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Benchmark Execution, Progress, Cancel, Summary, Drilldown & Compare
# ---------------------------------------------------------------------------


@router.post("/runs", response_model=BenchmarkRunDetailResponse)
def create_and_run_benchmark(
    payload: BenchmarkRunCreateRequest,
    db: DbSession,
    _: LocalAuthToken,
    search_fn: SearchExecutor = Depends(get_eval_search_executor),
    session_factory: Callable[[], Session] = Depends(get_eval_session_factory),
) -> BenchmarkRunDetailResponse:
    """Execute 4-configuration retrieval benchmark (synchronously or as background thread)."""
    ds_svc = _dataset_service(db)
    ds = ds_svc.get_dataset(payload.dataset_id)
    approved = ds_svc.list_approved_queries(ds.id)
    if not approved:
        raise AppError(
            f"Dataset '{ds.name}' has no human-verified queries. Verify at least one query before running a benchmark."
        )

    readiness = ds_svc.assess_corpus_readiness(db)
    if not readiness.sufficient_for_evaluation:
        raise AppError("; ".join(readiness.warnings) or "Insufficient indexed corpus for benchmark.")

    filters = RetrievalFilters(
        source_ids=payload.filters.source_ids,
        file_extensions=payload.filters.file_extensions,
        date_from=payload.filters.date_from,
        date_to=payload.filters.date_to,
    )

    AuditLogRepository(db).record(
        action="evaluation.benchmark_started",
        resource_type="benchmark_run",
        resource_id=str(ds.id),
        details={
            "configs": payload.selected_configs,
            "top_k": payload.top_k,
            "repetitions": payload.repetitions,
            "run_async": payload.run_async,
        },
    )

    if not payload.run_async:
        runner = RetrievalBenchmarkRunner(
            dataset_service=ds_svc,
            benchmark_store=SqlBenchmarkStore(db),
            search_fn=search_fn,
        )
        run = runner.run_benchmark(
            db,
            dataset_id=ds.id,
            selected_configs=payload.selected_configs,
            top_k=payload.top_k,
            candidate_k=payload.candidate_k,
            rrf_k=payload.rrf_k,
            repetitions=payload.repetitions,
            warmup_enabled=payload.warmup_enabled,
            filters=filters,
            notes=payload.notes,
        )
        return _serialize_run_detail(run)

    # Background sequential thread using its own SQLAlchemy Session cleanly
    run_id = uuid.uuid4()
    total_steps = len(payload.selected_configs) * len(approved)
    cancel_evt = threading.Event()
    initial_prog = BenchmarkRunProgress(
        total_steps=total_steps,
        completed_steps=0,
        current_config=payload.selected_configs[0],
        current_query_code=approved[0].query_code,
    )
    with _ACTIVE_LOCK:
        _CANCEL_FLAGS[run_id] = cancel_evt
        _ACTIVE_PROGRESS[run_id] = initial_prog
        _ACTIVE_META[run_id] = {"status": "running"}

    def _worker() -> None:
        bg_db = session_factory()
        try:
            bg_ds_svc = EvaluationDatasetService(store=SqlEvaluationDatasetStore(bg_db))
            bg_runner = RetrievalBenchmarkRunner(
                dataset_service=bg_ds_svc,
                benchmark_store=SqlBenchmarkStore(bg_db),
                search_fn=search_fn,
            )

            def _on_prog(p: BenchmarkRunProgress) -> None:
                with _ACTIVE_LOCK:
                    _ACTIVE_PROGRESS[run_id] = p

            completed = bg_runner.run_benchmark(
                bg_db,
                dataset_id=ds.id,
                selected_configs=payload.selected_configs,
                top_k=payload.top_k,
                candidate_k=payload.candidate_k,
                rrf_k=payload.rrf_k,
                repetitions=payload.repetitions,
                warmup_enabled=payload.warmup_enabled,
                filters=filters,
                is_cancelled=cancel_evt.is_set,
                progress_callback=_on_prog,
                notes=payload.notes,
                run_id=run_id,
            )
            with _ACTIVE_LOCK:
                _ACTIVE_META[run_id] = {"status": completed.status}
        except Exception:
            with _ACTIVE_LOCK:
                _ACTIVE_META[run_id] = {"status": "failed"}
        finally:
            bg_db.close()

    thread = threading.Thread(target=_worker, name=f"eval-bench-{run_id}", daemon=True)
    thread.start()

    # Return an immediate initial placeholder record while worker executes & writes DB
    pending = BenchmarkRunRecord(
        id=run_id,
        dataset_id=ds.id,
        dataset_name=ds.name,
        dataset_version=ds.version,
        status="running",
        selected_configs=list(payload.selected_configs),  # type: ignore[arg-type]
        config_snapshots={},
        top_k=payload.top_k,
        candidate_k=payload.candidate_k,
        rrf_k=payload.rrf_k,
        repetitions=payload.repetitions,
        warmup_enabled=payload.warmup_enabled,
        warmup_latencies_ms={},
        filters_snapshot={},
        corpus_snapshot={
            "indexed_document_count": readiness.indexed_document_count,
            "indexed_chunk_count": readiness.indexed_chunk_count,
            "embedded_chunk_count": readiness.embedded_chunk_count,
        },
        embedding_model="",
        embedding_dimension=384,
        reranker_model="",
        app_version="0.1.0",
        database_index_info={},
        total_queries=len(approved),
        eligible_queries=sum(1 for q in approved if (not q.is_unanswerable) and bool(q.positive_chunk_ids())),
        unanswerable_queries=sum(1 for q in approved if q.is_unanswerable),
        progress=initial_prog,
        notes=payload.notes,
    )
    return _serialize_run_detail(pending)


@router.get("/runs", response_model=BenchmarkRunsListResponse)
def list_benchmark_runs(
    db: DbSession,
    _: LocalAuthToken,
    dataset_id: uuid.UUID | None = None,
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> BenchmarkRunsListResponse:
    all_runs = SqlBenchmarkStore(db).list_all(dataset_id=dataset_id)
    sliced = all_runs[offset : offset + limit]
    return BenchmarkRunsListResponse(
        total=len(all_runs),
        items=[_serialize_run_list_item(r) for r in sliced],
    )


@router.post("/runs/compare", response_model=BenchmarkCompareResponse)
def compare_benchmark_runs(
    payload: BenchmarkCompareRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> BenchmarkCompareResponse:
    """Compare 2+ persisted benchmark runs chronologically across configurations & latencies."""
    store = SqlBenchmarkStore(db)
    loaded: list[BenchmarkRunRecord] = []
    seen_ids: set[uuid.UUID] = set()
    for rid in payload.run_ids:
        if rid in seen_ids:
            continue
        seen_ids.add(rid)
        run = store.get(rid)
        if run is None:
            raise ResourceNotFoundError(f"Benchmark run '{rid}' was not found.")
        loaded.append(run)

    if len(loaded) < 2:
        raise AppError("Provide at least two distinct benchmark run IDs to compare.")

    loaded.sort(key=lambda r: r.started_at)
    points: list[HistoricalRunConfigPointResponse] = []
    by_run_cfg: dict[tuple[uuid.UUID, str], HistoricalRunConfigPointResponse] = {}

    for run in loaded:
        for cfg_code, summary in sorted(run.config_summaries.items()):
            cm = summary.cutoff_metrics.get(payload.cutoff_k)
            if cm is None:
                continue
            snap = run.config_snapshots.get(cfg_code) or {}
            pt = HistoricalRunConfigPointResponse(
                run_id=run.id,
                dataset_name=run.dataset_name,
                dataset_version=run.dataset_version,
                started_at=run.started_at,
                config_code=cfg_code,
                config_name=str(snap.get("name") or cfg_code),
                eligible_queries=cm.eligible_queries,
                precision=cm.precision,
                recall=cm.recall,
                f1=cm.f1,
                mrr=cm.mrr,
                map=cm.map,
                ndcg=cm.ndcg,
                mean_latency_ms=summary.latency.mean_ms,
                median_latency_ms=summary.latency.median_ms,
                p95_latency_ms=summary.latency.p95_ms,
            )
            points.append(pt)
            by_run_cfg[(run.id, cfg_code)] = pt

    baseline_run = loaded[0]
    target_run = loaded[-1]
    deltas: list[HistoricalRunDeltaResponse] = []
    for cfg_code in ("A", "B", "C", "D"):
        b_pt = by_run_cfg.get((baseline_run.id, cfg_code))
        t_pt = by_run_cfg.get((target_run.id, cfg_code))
        if b_pt is None or t_pt is None:
            continue
        deltas.append(
            HistoricalRunDeltaResponse(
                config_code=cfg_code,
                baseline_run_id=baseline_run.id,
                target_run_id=target_run.id,
                precision_diff=t_pt.precision - b_pt.precision,
                recall_diff=t_pt.recall - b_pt.recall,
                f1_diff=t_pt.f1 - b_pt.f1,
                mrr_diff=t_pt.mrr - b_pt.mrr,
                map_diff=t_pt.map - b_pt.map,
                ndcg_diff=t_pt.ndcg - b_pt.ndcg,
                mean_latency_ms_diff=t_pt.mean_latency_ms - b_pt.mean_latency_ms,
                p95_latency_ms_diff=t_pt.p95_latency_ms - b_pt.p95_latency_ms,
            )
        )

    return BenchmarkCompareResponse(
        cutoff_k=payload.cutoff_k,
        runs=[_serialize_run_list_item(r) for r in loaded],
        points=points,
        deltas=deltas,
    )


@router.get("/runs/{run_id}", response_model=BenchmarkRunDetailResponse)
def get_benchmark_run(
    run_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> BenchmarkRunDetailResponse:
    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
    return _serialize_run_detail(run)


@router.get("/runs/{run_id}/progress", response_model=BenchmarkProgressResponse)
def get_benchmark_progress(
    run_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> BenchmarkProgressResponse:
    with _ACTIVE_LOCK:
        active_prog = _ACTIVE_PROGRESS.get(run_id)
        active_meta = _ACTIVE_META.get(run_id)
    if active_prog is not None and active_meta and active_meta.get("status") == "running":
        return BenchmarkProgressResponse(
            run_id=run_id,
            status="running",
            total_steps=active_prog.total_steps,
            completed_steps=active_prog.completed_steps,
            percent_complete=active_prog.percent_complete,
            current_config=active_prog.current_config,
            current_query_code=active_prog.current_query_code,
        )

    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
    return BenchmarkProgressResponse(
        run_id=run.id,
        status=run.status,
        total_steps=run.progress.total_steps,
        completed_steps=run.progress.completed_steps,
        percent_complete=run.progress.percent_complete,
        current_config=run.progress.current_config,
        current_query_code=run.progress.current_query_code,
    )


@router.post("/runs/{run_id}/cancel", response_model=BenchmarkProgressResponse)
def cancel_benchmark_run(
    run_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> BenchmarkProgressResponse:
    with _ACTIVE_LOCK:
        evt = _CANCEL_FLAGS.get(run_id)
        prog = _ACTIVE_PROGRESS.get(run_id)
    if evt is not None:
        evt.set()
        return BenchmarkProgressResponse(
            run_id=run_id,
            status="cancelling",
            total_steps=prog.total_steps if prog else 0,
            completed_steps=prog.completed_steps if prog else 0,
            percent_complete=prog.percent_complete if prog else 0.0,
            current_config=prog.current_config if prog else None,
            current_query_code=prog.current_query_code if prog else None,
        )

    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
    if run.status in ("completed", "cancelled", "failed"):
        return BenchmarkProgressResponse(
            run_id=run.id,
            status=run.status,
            total_steps=run.progress.total_steps,
            completed_steps=run.progress.completed_steps,
            percent_complete=run.progress.percent_complete,
            current_config=run.progress.current_config,
            current_query_code=run.progress.current_query_code,
        )
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Run cannot be cancelled.")


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_benchmark_run(
    run_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> Response:
    if not SqlBenchmarkStore(db).delete(run_id):
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/runs/{run_id}/results", response_model=BenchmarkQueryResultsPageResponse)
def get_benchmark_query_results(
    run_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
    config_code: str | None = None,
    category: str | None = None,
    query_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> BenchmarkQueryResultsPageResponse:
    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")

    items = run.query_results
    if config_code:
        norm_cfg = config_code.strip().upper()
        items = [r for r in items if r.config_code == norm_cfg]
    if category:
        items = [r for r in items if r.category == category]
    if query_id is not None:
        items = [r for r in items if r.query_id == query_id]

    total = len(items)
    sliced = items[offset : offset + limit]

    serialized = [
        BenchmarkQueryResultResponse(
            id=r.id,
            run_id=r.run_id,
            query_id=r.query_id if r.query_id.int != 0 else None,
            query_code=r.query_code,
            query_text=r.query_text,
            category=r.category,
            config_code=r.config_code,
            status=r.status,
            error_message=r.error_message,
            latency_ms=r.latency_ms,
            repetition_latencies_ms=r.repetition_latencies_ms,
            eligible_for_ranking_metrics=r.metrics.eligible_for_ranking_metrics if r.metrics else False,
            is_unanswerable=r.metrics.is_unanswerable if r.metrics else False,
            total_relevant_count=r.metrics.total_relevant_count if r.metrics else 0,
            deduplicated_retrieved_count=r.metrics.deduplicated_retrieved_count if r.metrics else 0,
            duplicate_retrieved_count=r.metrics.duplicate_retrieved_count if r.metrics else 0,
            cutoffs=(
                {
                    k: QueryCutoffMetricsResponse(
                        k=cm.k,
                        precision=cm.precision,
                        recall=cm.recall,
                        f1=cm.f1,
                        reciprocal_rank=cm.reciprocal_rank,
                        average_precision=cm.average_precision,
                        ndcg=cm.ndcg,
                        hit=cm.hit,
                        success=cm.success,
                        relevant_retrieved_count=cm.relevant_retrieved_count,
                        retrieved_count=cm.retrieved_count,
                    )
                    for k, cm in r.metrics.cutoffs.items()
                }
                if r.metrics
                else {}
            ),
            retrieved_hits=[
                BenchmarkRetrievedHitResponse(
                    chunk_id=h.chunk_id,
                    document_id=h.document_id,
                    file_name=h.file_name,
                    chunk_index=h.chunk_index,
                    page_number=h.page_number,
                    rank=h.rank,
                    score=h.score,
                    keyword_score=h.keyword_score,
                    vector_score=h.vector_score,
                    rrf_score=h.rrf_score,
                    rerank_score=h.rerank_score,
                    matched_by=h.matched_by,
                    relevance_grade=h.relevance_grade,
                    excerpt=h.excerpt,
                )
                for h in r.retrieved_hits
            ],
        )
        for r in sliced
    ]

    return BenchmarkQueryResultsPageResponse(
        run_id=run.id,
        total=total,
        limit=limit,
        offset=offset,
        items=serialized,
    )


@router.get("/runs/{run_id}/export/json")
def export_benchmark_json(
    run_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> Response:
    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
    detail = _serialize_run_detail(run).model_dump(mode="json")
    page = get_benchmark_query_results(run_id, db, _, limit=200, offset=0).model_dump(mode="json")
    payload = {
        "schema_version": "1.0",
        "benchmark_run": detail,
        "query_results": page["items"],
    }
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="benchmark-run-{run_id}.json"'
        },
    )


@router.get("/runs/{run_id}/export/csv")
def export_benchmark_csv(
    run_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> Response:
    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "section",
            "run_id",
            "dataset_name",
            "dataset_version",
            "config_code",
            "cutoff_k",
            "category",
            "query_code",
            "query_text",
            "eligible_queries",
            "precision",
            "recall",
            "f1",
            "mrr",
            "map",
            "ndcg",
            "hit_rate",
            "mean_latency_ms",
            "median_latency_ms",
            "p95_latency_ms",
            "status",
        ]
    )

    for cfg_code in sorted(run.config_summaries.keys()):
        summary = run.config_summaries[cfg_code]
        for k in sorted(summary.cutoff_metrics.keys()):
            cm = summary.cutoff_metrics[k]
            writer.writerow(
                [
                    "aggregate_overall",
                    str(run.id),
                    run.dataset_name,
                    run.dataset_version,
                    cfg_code,
                    k,
                    "__all__",
                    "",
                    "",
                    cm.eligible_queries,
                    round(cm.precision, 6),
                    round(cm.recall, 6),
                    round(cm.f1, 6),
                    round(cm.mrr, 6),
                    round(cm.map, 6),
                    round(cm.ndcg, 6),
                    round(cm.hit_rate, 6),
                    summary.latency.mean_ms,
                    summary.latency.median_ms,
                    summary.latency.p95_ms,
                    run.status,
                ]
            )
        for cat, cat_map in sorted(summary.category_metrics.items()):
            for k in sorted(cat_map.keys()):
                cm = cat_map[k]
                writer.writerow(
                    [
                        "aggregate_category",
                        str(run.id),
                        run.dataset_name,
                        run.dataset_version,
                        cfg_code,
                        k,
                        cat,
                        "",
                        "",
                        cm.eligible_queries,
                        round(cm.precision, 6),
                        round(cm.recall, 6),
                        round(cm.f1, 6),
                        round(cm.mrr, 6),
                        round(cm.map, 6),
                        round(cm.ndcg, 6),
                        round(cm.hit_rate, 6),
                        "",
                        "",
                        "",
                        run.status,
                    ]
                )

    for qr in run.query_results:
        for k, cm in (qr.metrics.cutoffs.items() if qr.metrics else []):
            writer.writerow(
                [
                    "query_result",
                    str(run.id),
                    run.dataset_name,
                    run.dataset_version,
                    qr.config_code,
                    k,
                    qr.category,
                    qr.query_code,
                    qr.query_text,
                    1 if (qr.metrics and qr.metrics.eligible_for_ranking_metrics) else 0,
                    round(cm.precision, 6),
                    round(cm.recall, 6),
                    round(cm.f1, 6),
                    round(cm.reciprocal_rank, 6),
                    round(cm.average_precision, 6),
                    round(cm.ndcg, 6),
                    round(cm.hit, 6),
                    qr.latency_ms,
                    "",
                    "",
                    qr.status,
                ]
            )

    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="benchmark-run-{run_id}.csv"'
        },
    )


def _optional_compare_payload(
    compare_run_ids: str | None,
    cutoff_k: int,
    db: Session,
    token: str,
) -> dict | None:
    if not compare_run_ids:
        return None
    ids = [uuid.UUID(s.strip()) for s in compare_run_ids.split(",") if s.strip()]
    if len(ids) < 2:
        return None
    cmp = compare_benchmark_runs(BenchmarkCompareRequest(run_ids=ids, cutoff_k=cutoff_k), db, token)
    return cmp.model_dump(mode="json")


@router.get("/runs/{run_id}/export/report")
def export_benchmark_academic_report(
    run_id: uuid.UUID,
    db: DbSession,
    token: LocalAuthToken,
    format: Literal["pdf", "markdown"] = Query(default="pdf"),
    cutoff_k: int = Query(default=5, ge=1, le=50),
    compare_run_ids: str | None = Query(default=None),
) -> Response:
    """Export a 13-section academic B.Tech benchmark report (PDF with embedded vector figures or Markdown)."""
    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
    compare = _optional_compare_payload(compare_run_ids, cutoff_k, db, token)
    if format == "markdown":
        md = generate_academic_markdown_report(run, cutoff_k=cutoff_k, compare=compare)
        return Response(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="benchmark-report-{run_id}.md"'
            },
        )
    pdf_bytes = generate_academic_pdf_report(run, cutoff_k=cutoff_k, compare=compare)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="benchmark-report-{run_id}.pdf"'
        },
    )


@router.get("/runs/{run_id}/figures/{figure_id}.png")
def export_benchmark_figure_png(
    run_id: uuid.UUID,
    figure_id: str,
    db: DbSession,
    token: LocalAuthToken,
    cutoff_k: int = Query(default=5, ge=1, le=50),
    dpi: int = Query(default=300, ge=72, le=600),
    compare_run_ids: str | None = Query(default=None),
) -> Response:
    """Render high-resolution PNG figure (300 DPI default) from real measured run results."""
    if figure_id not in {"1", "2", "3", "4", "5", "6", "7"}:
        raise AppError("figure_id must be one of 1, 2, 3, 4, 5, 6, 7.")
    run = SqlBenchmarkStore(db).get(run_id)
    if run is None:
        raise ResourceNotFoundError(f"Benchmark run '{run_id}' was not found.")
    compare = _optional_compare_payload(compare_run_ids, cutoff_k, db, token)
    png_bytes = render_figure_png(
        run,
        figure_id,
        cutoff_k=cutoff_k,
        compare=compare,
        dpi=dpi,
    )
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="figure-{figure_id}-run-{run_id}.png"'
        },
    )
