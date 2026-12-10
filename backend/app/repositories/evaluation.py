"""SQLAlchemy PostgreSQL stores bridging evaluation services to ORM tables."""

from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.evaluation import (
    BenchmarkConfiguration,
    BenchmarkMetricSummary,
    BenchmarkQueryResult,
    BenchmarkRun,
    EvaluationDataset,
    EvaluationQuery,
    EvaluationRelevanceLabel,
    LiveComparisonRelevanceLabel,
    LiveSearchComparison,
)
from app.services.evaluation.live_comparison import (
    LiveComparisonLabelRecord,
    LiveComparisonRecord,
)
from app.services.evaluation.datasets import (
    EvaluationDatasetRecord,
    EvaluationQueryRecord,
    EvaluationRelevanceLabelRecord,
    validate_relevance_grade,
)
from app.services.evaluation.metrics import (
    BaselineComparisonDelta,
    ConfigurationMetricSummary,
    CutoffAggregateMetrics,
    LatencySummary,
    PairedBootstrapCI,
    QueryCutoffMetrics,
    QueryEvaluationMetrics,
)
from app.services.evaluation.runner import (
    BenchmarkQueryResultRecord,
    BenchmarkRetrievedHitSnapshot,
    BenchmarkRunProgress,
    BenchmarkRunRecord,
)


class SqlEvaluationDatasetStore:
    """PostgreSQL DatasetStore backed by EvaluationDataset / Query / RelevanceLabel tables."""

    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def _to_dataset_record(row: EvaluationDataset) -> EvaluationDatasetRecord:
        queries: list[EvaluationQueryRecord] = []
        for q_row in row.queries:
            labels = [
                EvaluationRelevanceLabelRecord(
                    id=l_row.id,
                    query_id=l_row.query_id,
                    document_id=l_row.document_id,
                    chunk_id=l_row.chunk_id,
                    relevance_grade=validate_relevance_grade(l_row.relevance_grade),
                    notes=l_row.notes,
                    verified_by=l_row.verified_by,
                    created_at=l_row.created_at,
                    updated_at=l_row.updated_at,
                )
                for l_row in q_row.relevance_labels
            ]
            queries.append(
                EvaluationQueryRecord(
                    id=q_row.id,
                    dataset_id=q_row.dataset_id,
                    query_code=q_row.query_code,
                    query_text=q_row.query_text,
                    category=q_row.category,  # type: ignore[arg-type]
                    expected_document_ids=[uuid.UUID(d) for d in (q_row.expected_document_ids or [])],
                    relevance_labels=labels,
                    notes=q_row.notes,
                    is_verified=q_row.is_verified,
                    source=q_row.source,  # type: ignore[arg-type]
                    created_at=q_row.created_at,
                    updated_at=q_row.updated_at,
                )
            )
        return EvaluationDatasetRecord(
            id=row.id,
            name=row.name,
            description=row.description,
            version=row.version,
            queries=queries,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _sync_orm_from_record(self, orm_ds: EvaluationDataset, record: EvaluationDatasetRecord) -> None:
        orm_ds.name = record.name
        orm_ds.description = record.description
        orm_ds.version = record.version
        orm_ds.updated_at = record.updated_at

        existing_queries = {q.id: q for q in orm_ds.queries}
        desired_ids = {q.id for q in record.queries}

        # Remove deleted queries
        orm_ds.queries[:] = [q for q in orm_ds.queries if q.id in desired_ids]

        for q_rec in record.queries:
            orm_q = existing_queries.get(q_rec.id)
            if orm_q is None:
                orm_q = EvaluationQuery(
                    id=q_rec.id,
                    dataset_id=record.id,
                    query_code=q_rec.query_code,
                    query_text=q_rec.query_text,
                    category=q_rec.category,
                    expected_document_ids=[str(d) for d in q_rec.expected_document_ids],
                    notes=q_rec.notes,
                    is_verified=q_rec.is_verified,
                    source=q_rec.source,
                    created_at=q_rec.created_at,
                    updated_at=q_rec.updated_at,
                )
                orm_ds.queries.append(orm_q)
            else:
                orm_q.query_code = q_rec.query_code
                orm_q.query_text = q_rec.query_text
                orm_q.category = q_rec.category
                orm_q.expected_document_ids = [str(d) for d in q_rec.expected_document_ids]
                orm_q.notes = q_rec.notes
                orm_q.is_verified = q_rec.is_verified
                orm_q.source = q_rec.source
                orm_q.updated_at = q_rec.updated_at

            existing_labels = {lbl.id: lbl for lbl in orm_q.relevance_labels}
            desired_lbl_ids = {lbl.id for lbl in q_rec.relevance_labels}
            orm_q.relevance_labels[:] = [lbl for lbl in orm_q.relevance_labels if lbl.id in desired_lbl_ids]

            for lbl_rec in q_rec.relevance_labels:
                orm_lbl = existing_labels.get(lbl_rec.id)
                if orm_lbl is None:
                    orm_q.relevance_labels.append(
                        EvaluationRelevanceLabel(
                            id=lbl_rec.id,
                            query_id=q_rec.id,
                            document_id=lbl_rec.document_id,
                            chunk_id=lbl_rec.chunk_id,
                            relevance_grade=int(lbl_rec.relevance_grade),
                            notes=lbl_rec.notes,
                            verified_by=lbl_rec.verified_by,
                            created_at=lbl_rec.created_at,
                            updated_at=lbl_rec.updated_at,
                        )
                    )
                else:
                    orm_lbl.document_id = lbl_rec.document_id
                    orm_lbl.chunk_id = lbl_rec.chunk_id
                    orm_lbl.relevance_grade = int(lbl_rec.relevance_grade)
                    orm_lbl.notes = lbl_rec.notes
                    orm_lbl.verified_by = lbl_rec.verified_by
                    orm_lbl.updated_at = lbl_rec.updated_at

    def create(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord:
        orm_ds = EvaluationDataset(
            id=dataset.id,
            name=dataset.name,
            description=dataset.description,
            version=dataset.version,
            created_at=dataset.created_at,
            updated_at=dataset.updated_at,
        )
        self._sync_orm_from_record(orm_ds, dataset)
        self.db.add(orm_ds)
        self.db.commit()
        return self.get(dataset.id) or dataset

    def get(self, dataset_id: uuid.UUID) -> EvaluationDatasetRecord | None:
        stmt = (
            select(EvaluationDataset)
            .options(selectinload(EvaluationDataset.queries).selectinload(EvaluationQuery.relevance_labels))
            .where(EvaluationDataset.id == dataset_id)
        )
        row = self.db.execute(stmt).scalar_one_or_none()
        return self._to_dataset_record(row) if row is not None else None

    def list_all(self) -> list[EvaluationDatasetRecord]:
        stmt = (
            select(EvaluationDataset)
            .options(selectinload(EvaluationDataset.queries).selectinload(EvaluationQuery.relevance_labels))
            .order_by(EvaluationDataset.created_at.desc())
        )
        rows = self.db.execute(stmt).scalars().all()
        return [self._to_dataset_record(r) for r in rows]

    def save(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord:
        stmt = (
            select(EvaluationDataset)
            .options(selectinload(EvaluationDataset.queries).selectinload(EvaluationQuery.relevance_labels))
            .where(EvaluationDataset.id == dataset.id)
        )
        orm_ds = self.db.execute(stmt).scalar_one_or_none()
        if orm_ds is None:
            return self.create(dataset)
        self._sync_orm_from_record(orm_ds, dataset)
        self.db.commit()
        return self.get(dataset.id) or dataset

    def delete(self, dataset_id: uuid.UUID) -> bool:
        row = self.db.execute(
            select(EvaluationDataset).where(EvaluationDataset.id == dataset_id)
        ).scalar_one_or_none()
        if row is None:
            return False
        self.db.delete(row)
        self.db.commit()
        return True


class SqlBenchmarkStore:
    """PostgreSQL BenchmarkStore backed by BenchmarkRun/Configuration/QueryResult/MetricSummary tables."""

    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def _serialize_deltas(deltas: dict[str, list[BaselineComparisonDelta]]) -> dict[str, Any]:
        return {
            cfg: [
                {
                    "baseline_name": d.baseline_name,
                    "metric_name": d.metric_name,
                    "cutoff_k": d.cutoff_k,
                    "baseline_value": d.baseline_value,
                    "candidate_value": d.candidate_value,
                    "absolute_diff": d.absolute_diff,
                    "percentage_point_diff": d.percentage_point_diff,
                    "relative_pct_change": d.relative_pct_change,
                }
                for d in items
            ]
            for cfg, items in deltas.items()
        }

    @staticmethod
    def _deserialize_deltas(raw: dict[str, Any]) -> dict[str, list[BaselineComparisonDelta]]:
        return {
            cfg: [
                BaselineComparisonDelta(
                    baseline_name=d["baseline_name"],
                    metric_name=d["metric_name"],
                    cutoff_k=d.get("cutoff_k"),
                    baseline_value=float(d["baseline_value"]),
                    candidate_value=float(d["candidate_value"]),
                    absolute_diff=float(d["absolute_diff"]),
                    percentage_point_diff=d.get("percentage_point_diff"),
                    relative_pct_change=d.get("relative_pct_change"),
                )
                for d in items
            ]
            for cfg, items in (raw or {}).items()
        }

    @staticmethod
    def _serialize_cis(cis: dict[str, list[PairedBootstrapCI]]) -> dict[str, Any]:
        return {
            cfg: [
                {
                    "metric_name": c.metric_name,
                    "cutoff_k": c.cutoff_k,
                    "n_queries": c.n_queries,
                    "n_bootstrap": c.n_bootstrap,
                    "mean_diff": c.mean_diff,
                    "ci_lower": c.ci_lower,
                    "ci_upper": c.ci_upper,
                    "statistically_significant": c.statistically_significant,
                }
                for c in items
            ]
            for cfg, items in cis.items()
        }

    @staticmethod
    def _deserialize_cis(raw: dict[str, Any]) -> dict[str, list[PairedBootstrapCI]]:
        return {
            cfg: [
                PairedBootstrapCI(
                    metric_name=c["metric_name"],
                    cutoff_k=int(c["cutoff_k"]),
                    n_queries=int(c["n_queries"]),
                    n_bootstrap=int(c["n_bootstrap"]),
                    mean_diff=float(c["mean_diff"]),
                    ci_lower=float(c["ci_lower"]),
                    ci_upper=float(c["ci_upper"]),
                    statistically_significant=bool(c["statistically_significant"]),
                )
                for c in items
            ]
            for cfg, items in (raw or {}).items()
        }

    @staticmethod
    def _serialize_query_metrics(qm: QueryEvaluationMetrics | None) -> dict[str, Any]:
        if qm is None:
            return {}
        return {
            "eligible_for_ranking_metrics": qm.eligible_for_ranking_metrics,
            "is_unanswerable": qm.is_unanswerable,
            "total_relevant_count": qm.total_relevant_count,
            "deduplicated_retrieved_count": qm.deduplicated_retrieved_count,
            "duplicate_retrieved_count": qm.duplicate_retrieved_count,
            "latency_ms": qm.latency_ms,
            "cutoffs": {
                str(k): {
                    "k": cm.k,
                    "precision": cm.precision,
                    "recall": cm.recall,
                    "f1": cm.f1,
                    "reciprocal_rank": cm.reciprocal_rank,
                    "average_precision": cm.average_precision,
                    "ndcg": cm.ndcg,
                    "hit": cm.hit,
                    "success": cm.success,
                    "relevant_retrieved_count": cm.relevant_retrieved_count,
                    "retrieved_count": cm.retrieved_count,
                }
                for k, cm in qm.cutoffs.items()
            },
        }

    @staticmethod
    def _deserialize_query_metrics(
        query_id: uuid.UUID,
        category: str,
        raw: dict[str, Any],
    ) -> QueryEvaluationMetrics | None:
        if not raw or "cutoffs" not in raw:
            return None
        cutoffs = {
            int(k_str): QueryCutoffMetrics(
                k=int(cm["k"]),
                precision=float(cm["precision"]),
                recall=float(cm["recall"]),
                f1=float(cm["f1"]),
                reciprocal_rank=float(cm["reciprocal_rank"]),
                average_precision=float(cm["average_precision"]),
                ndcg=float(cm["ndcg"]),
                hit=float(cm["hit"]),
                success=float(cm["success"]),
                relevant_retrieved_count=int(cm["relevant_retrieved_count"]),
                retrieved_count=int(cm["retrieved_count"]),
            )
            for k_str, cm in (raw.get("cutoffs") or {}).items()
        }
        return QueryEvaluationMetrics(
            query_id=query_id,
            category=category,
            is_unanswerable=bool(raw.get("is_unanswerable", False)),
            eligible_for_ranking_metrics=bool(raw.get("eligible_for_ranking_metrics", False)),
            total_relevant_count=int(raw.get("total_relevant_count", 0)),
            deduplicated_retrieved_count=int(raw.get("deduplicated_retrieved_count", 0)),
            duplicate_retrieved_count=int(raw.get("duplicate_retrieved_count", 0)),
            latency_ms=float(raw.get("latency_ms", 0.0)),
            cutoffs=cutoffs,
        )

    def _to_run_record(self, row: BenchmarkRun) -> BenchmarkRunRecord:
        cfg_snapshots = {
            c.config_code: {
                "code": c.config_code,
                "name": c.name,
                "search_mode": c.search_mode,
                "use_reranker": c.use_reranker,
                "candidate_k": c.candidate_k,
                "rrf_k": c.rrf_k,
                "top_k": c.top_k,
                "description": c.description,
            }
            for c in row.configurations
        }

        summaries: dict[str, ConfigurationMetricSummary] = {}
        grouped_overall: dict[str, list[BenchmarkMetricSummary]] = {}
        grouped_cats: dict[str, dict[str, dict[int, CutoffAggregateMetrics]]] = {}
        for m in row.metric_summaries:
            if m.category == "__all__":
                grouped_overall.setdefault(m.config_code, []).append(m)
            else:
                grouped_cats.setdefault(m.config_code, {}).setdefault(m.category, {})[
                    m.cutoff_k
                ] = CutoffAggregateMetrics(
                    k=m.cutoff_k,
                    eligible_queries=m.eligible_queries,
                    precision=m.precision,
                    recall=m.recall,
                    f1=m.f1,
                    mrr=m.mrr,
                    map=m.map,
                    ndcg=m.ndcg,
                    hit_rate=m.hit_rate,
                    success_rate=m.success_rate,
                )

        for cfg_code, m_list in grouped_overall.items():
            head = m_list[0]
            cutoff_map = {
                m.cutoff_k: CutoffAggregateMetrics(
                    k=m.cutoff_k,
                    eligible_queries=m.eligible_queries,
                    precision=m.precision,
                    recall=m.recall,
                    f1=m.f1,
                    mrr=m.mrr,
                    map=m.map,
                    ndcg=m.ndcg,
                    hit_rate=m.hit_rate,
                    success_rate=m.success_rate,
                )
                for m in m_list
            }
            summaries[cfg_code] = ConfigurationMetricSummary(
                config_code=cfg_code,
                total_queries=head.total_queries,
                eligible_queries=head.eligible_queries,
                unanswerable_queries=head.unanswerable_queries,
                zero_relevant_queries=head.zero_relevant_queries,
                unanswerable_empty_retrieval_count=head.unanswerable_empty_retrieval_count,
                failed_queries=head.failed_queries,
                cutoff_metrics=cutoff_map,
                latency=LatencySummary(
                    sample_count=head.latency_sample_count,
                    mean_ms=head.mean_latency_ms,
                    median_ms=head.median_latency_ms,
                    p95_ms=head.p95_latency_ms,
                    min_ms=head.min_latency_ms,
                    max_ms=head.max_latency_ms,
                ),
                category_metrics=grouped_cats.get(cfg_code, {}),
            )

        query_results: list[BenchmarkQueryResultRecord] = []
        for qr in row.query_results:
            qid = qr.query_id or uuid.UUID(int=0)
            hits = [
                BenchmarkRetrievedHitSnapshot(
                    chunk_id=uuid.UUID(h["chunk_id"]),
                    document_id=uuid.UUID(h["document_id"]),
                    file_name=h["file_name"],
                    chunk_index=int(h["chunk_index"]),
                    page_number=h.get("page_number"),
                    rank=int(h["rank"]),
                    score=float(h["score"]),
                    keyword_score=h.get("keyword_score"),
                    vector_score=h.get("vector_score"),
                    rrf_score=float(h.get("rrf_score", 0.0)),
                    rerank_score=h.get("rerank_score"),
                    matched_by=list(h.get("matched_by") or []),
                    relevance_grade=h.get("relevance_grade"),
                    excerpt=h.get("excerpt", ""),
                )
                for h in (qr.retrieved_hits or [])
            ]
            query_results.append(
                BenchmarkQueryResultRecord(
                    id=qr.id,
                    run_id=qr.run_id,
                    query_id=qid,
                    query_code=qr.query_code,
                    query_text=qr.query_text,
                    category=qr.category,
                    config_code=qr.config_code,  # type: ignore[arg-type]
                    status=qr.status,  # type: ignore[arg-type]
                    error_message=qr.error_message,
                    latency_ms=qr.latency_ms,
                    repetition_latencies_ms=list(qr.repetition_latencies_ms or []),
                    retrieved_hits=hits,
                    metrics=self._deserialize_query_metrics(qid, qr.category, qr.metrics_payload or {}),
                )
            )

        prog_raw = row.progress_snapshot or {}
        progress = BenchmarkRunProgress(
            total_steps=int(prog_raw.get("total_steps", 0)),
            completed_steps=int(prog_raw.get("completed_steps", 0)),
            current_config=prog_raw.get("current_config"),
            current_query_code=prog_raw.get("current_query_code"),
        )

        return BenchmarkRunRecord(
            id=row.id,
            dataset_id=row.dataset_id or uuid.UUID(int=0),
            dataset_name=row.dataset_name,
            dataset_version=row.dataset_version,
            status=row.status,  # type: ignore[arg-type]
            selected_configs=list(row.selected_configs or []),  # type: ignore[arg-type]
            config_snapshots=cfg_snapshots,
            top_k=row.top_k,
            candidate_k=row.candidate_k,
            rrf_k=row.rrf_k,
            repetitions=row.repetitions,
            warmup_enabled=row.warmup_enabled,
            warmup_latencies_ms=dict(row.warmup_latencies_ms or {}),
            filters_snapshot=dict(row.filters_snapshot or {}),
            corpus_snapshot=dict(row.corpus_snapshot or {}),
            embedding_model=row.embedding_model,
            embedding_dimension=row.embedding_dimension,
            reranker_model=row.reranker_model,
            app_version=row.app_version,
            database_index_info=dict(row.database_index_info or {}),
            total_queries=row.total_queries,
            eligible_queries=row.eligible_queries,
            unanswerable_queries=row.unanswerable_queries,
            config_summaries=summaries,
            baseline_deltas=self._deserialize_deltas(row.baseline_deltas),
            paired_confidence_intervals=self._deserialize_cis(row.paired_confidence_intervals),
            query_results=query_results,
            progress=progress,
            errors=list(row.errors or []),
            notes=row.notes,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )

    def _sync_orm_run(self, orm_run: BenchmarkRun, run: BenchmarkRunRecord) -> None:
        # Check if parent dataset row still exists to satisfy FK cleanly when null/deleted
        ds_exists = self.db.execute(
            select(EvaluationDataset.id).where(EvaluationDataset.id == run.dataset_id)
        ).scalar_one_or_none()
        orm_run.dataset_id = ds_exists
        orm_run.dataset_name = run.dataset_name
        orm_run.dataset_version = run.dataset_version
        orm_run.status = run.status
        orm_run.selected_configs = list(run.selected_configs)
        orm_run.top_k = run.top_k
        orm_run.candidate_k = run.candidate_k
        orm_run.rrf_k = run.rrf_k
        orm_run.repetitions = run.repetitions
        orm_run.warmup_enabled = run.warmup_enabled
        orm_run.warmup_latencies_ms = dict(run.warmup_latencies_ms)
        orm_run.filters_snapshot = dict(run.filters_snapshot)
        orm_run.corpus_snapshot = dict(run.corpus_snapshot)
        orm_run.embedding_model = run.embedding_model
        orm_run.embedding_dimension = run.embedding_dimension
        orm_run.reranker_model = run.reranker_model
        orm_run.app_version = run.app_version
        orm_run.database_index_info = dict(run.database_index_info)
        orm_run.total_queries = run.total_queries
        orm_run.eligible_queries = run.eligible_queries
        orm_run.unanswerable_queries = run.unanswerable_queries
        orm_run.baseline_deltas = self._serialize_deltas(run.baseline_deltas)
        orm_run.paired_confidence_intervals = self._serialize_cis(run.paired_confidence_intervals)
        orm_run.progress_snapshot = {
            "total_steps": run.progress.total_steps,
            "completed_steps": run.progress.completed_steps,
            "current_config": run.progress.current_config,
            "current_query_code": run.progress.current_query_code,
        }
        orm_run.errors = list(run.errors)
        orm_run.notes = run.notes
        orm_run.started_at = run.started_at
        orm_run.completed_at = run.completed_at

        existing_cfgs = {c.config_code: c for c in orm_run.configurations}
        cfg_id_by_code: dict[str, uuid.UUID] = {}
        for cfg_code, snap in run.config_snapshots.items():
            orm_cfg = existing_cfgs.get(cfg_code)
            if orm_cfg is None:
                orm_cfg = BenchmarkConfiguration(
                    id=uuid.uuid4(),
                    run_id=orm_run.id,
                    config_code=cfg_code,
                    name=str(snap["name"]),
                    search_mode=str(snap["search_mode"]),
                    use_reranker=bool(snap["use_reranker"]),
                    candidate_k=int(snap["candidate_k"]),
                    rrf_k=int(snap["rrf_k"]),
                    top_k=int(snap["top_k"]),
                    description=snap.get("description"),
                )
                orm_run.configurations.append(orm_cfg)
            cfg_id_by_code[cfg_code] = orm_cfg.id

        # Replace metric summaries cleanly with current snapshot
        orm_run.metric_summaries.clear()
        self.db.flush()
        for cfg_code, summary in run.config_summaries.items():
            cfg_id = cfg_id_by_code.get(cfg_code)
            for cutoff_k, cm in summary.cutoff_metrics.items():
                orm_run.metric_summaries.append(
                    BenchmarkMetricSummary(
                        run_id=orm_run.id,
                        configuration_id=cfg_id,
                        config_code=cfg_code,
                        cutoff_k=cutoff_k,
                        category="__all__",
                        total_queries=summary.total_queries,
                        eligible_queries=cm.eligible_queries,
                        unanswerable_queries=summary.unanswerable_queries,
                        zero_relevant_queries=summary.zero_relevant_queries,
                        unanswerable_empty_retrieval_count=summary.unanswerable_empty_retrieval_count,
                        failed_queries=summary.failed_queries,
                        precision=cm.precision,
                        recall=cm.recall,
                        f1=cm.f1,
                        mrr=cm.mrr,
                        map=cm.map,
                        ndcg=cm.ndcg,
                        hit_rate=cm.hit_rate,
                        success_rate=cm.success_rate,
                        latency_sample_count=summary.latency.sample_count,
                        mean_latency_ms=summary.latency.mean_ms,
                        median_latency_ms=summary.latency.median_ms,
                        p95_latency_ms=summary.latency.p95_ms,
                        min_latency_ms=summary.latency.min_ms,
                        max_latency_ms=summary.latency.max_ms,
                    )
                )
            for cat, cat_cutoffs in summary.category_metrics.items():
                for cutoff_k, cm in cat_cutoffs.items():
                    orm_run.metric_summaries.append(
                        BenchmarkMetricSummary(
                            run_id=orm_run.id,
                            configuration_id=cfg_id,
                            config_code=cfg_code,
                            cutoff_k=cutoff_k,
                            category=cat,
                            total_queries=cm.eligible_queries,
                            eligible_queries=cm.eligible_queries,
                            unanswerable_queries=0,
                            zero_relevant_queries=0,
                            unanswerable_empty_retrieval_count=0,
                            failed_queries=0,
                            precision=cm.precision,
                            recall=cm.recall,
                            f1=cm.f1,
                            mrr=cm.mrr,
                            map=cm.map,
                            ndcg=cm.ndcg,
                            hit_rate=cm.hit_rate,
                            success_rate=cm.success_rate,
                            latency_sample_count=summary.latency.sample_count,
                            mean_latency_ms=summary.latency.mean_ms,
                            median_latency_ms=summary.latency.median_ms,
                            p95_latency_ms=summary.latency.p95_ms,
                            min_latency_ms=summary.latency.min_ms,
                            max_latency_ms=summary.latency.max_ms,
                        )
                    )

        # Synchronize query results by ID cleanly without touching duplicate rows
        existing_qrs = {qr.id: qr for qr in orm_run.query_results}
        existing_query_ids = set(
            self.db.execute(
                select(EvaluationQuery.id).where(
                    EvaluationQuery.id.in_([qr.query_id for qr in run.query_results])
                )
            ).scalars().all()
        ) if run.query_results else set()

        for qr in run.query_results:
            if qr.id in existing_qrs:
                continue
            orm_run.query_results.append(
                BenchmarkQueryResult(
                    id=qr.id,
                    run_id=orm_run.id,
                    configuration_id=cfg_id_by_code.get(qr.config_code),
                    query_id=qr.query_id if qr.query_id in existing_query_ids else None,
                    query_code=qr.query_code,
                    query_text=qr.query_text,
                    category=qr.category,
                    config_code=qr.config_code,
                    status=qr.status,
                    error_message=qr.error_message,
                    latency_ms=qr.latency_ms,
                    repetition_latencies_ms=list(qr.repetition_latencies_ms),
                    retrieved_hits=[
                        {
                            "chunk_id": str(h.chunk_id),
                            "document_id": str(h.document_id),
                            "file_name": h.file_name,
                            "chunk_index": h.chunk_index,
                            "page_number": h.page_number,
                            "rank": h.rank,
                            "score": h.score,
                            "keyword_score": h.keyword_score,
                            "vector_score": h.vector_score,
                            "rrf_score": h.rrf_score,
                            "rerank_score": h.rerank_score,
                            "matched_by": h.matched_by,
                            "relevance_grade": h.relevance_grade,
                            "excerpt": h.excerpt,
                        }
                        for h in qr.retrieved_hits
                    ],
                    metrics_payload=self._serialize_query_metrics(qr.metrics),
                )
            )

    def create(self, run: BenchmarkRunRecord) -> BenchmarkRunRecord:
        orm_run = BenchmarkRun(id=run.id, dataset_name=run.dataset_name, dataset_version=run.dataset_version, embedding_model=run.embedding_model, reranker_model=run.reranker_model)
        self._sync_orm_run(orm_run, run)
        self.db.add(orm_run)
        self.db.commit()
        return self.get(run.id) or run

    def save(self, run: BenchmarkRunRecord) -> BenchmarkRunRecord:
        stmt = (
            select(BenchmarkRun)
            .options(
                selectinload(BenchmarkRun.configurations),
                selectinload(BenchmarkRun.query_results),
                selectinload(BenchmarkRun.metric_summaries),
            )
            .where(BenchmarkRun.id == run.id)
        )
        orm_run = self.db.execute(stmt).scalar_one_or_none()
        if orm_run is None:
            return self.create(run)
        self._sync_orm_run(orm_run, run)
        self.db.commit()
        return self.get(run.id) or run

    def get(self, run_id: uuid.UUID) -> BenchmarkRunRecord | None:
        stmt = (
            select(BenchmarkRun)
            .options(
                selectinload(BenchmarkRun.configurations),
                selectinload(BenchmarkRun.query_results),
                selectinload(BenchmarkRun.metric_summaries),
            )
            .where(BenchmarkRun.id == run_id)
        )
        row = self.db.execute(stmt).scalar_one_or_none()
        return self._to_run_record(row) if row is not None else None

    def list_all(self, *, dataset_id: uuid.UUID | None = None) -> list[BenchmarkRunRecord]:
        stmt = (
            select(BenchmarkRun)
            .options(
                selectinload(BenchmarkRun.configurations),
                selectinload(BenchmarkRun.query_results),
                selectinload(BenchmarkRun.metric_summaries),
            )
            .order_by(BenchmarkRun.started_at.desc())
        )
        if dataset_id is not None:
            stmt = stmt.where(BenchmarkRun.dataset_id == dataset_id)
        rows = self.db.execute(stmt).scalars().all()
        return [self._to_run_record(r) for r in rows]

    def delete(self, run_id: uuid.UUID) -> bool:
        row = self.db.execute(
            select(BenchmarkRun).where(BenchmarkRun.id == run_id)
        ).scalar_one_or_none()
        if row is None:
            return False
        self.db.delete(row)
        self.db.commit()
        return True


class SqlLiveComparisonStore:
    """SQLAlchemy persistence for saved query-wise comparisons & human labels."""

    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def _to_record(row: LiveSearchComparison) -> LiveComparisonRecord:
        return LiveComparisonRecord(
            id=row.id,
            query_text=row.query_text,
            top_k=row.top_k,
            candidate_k=row.candidate_k,
            rrf_k=row.rrf_k,
            filters_snapshot=dict(row.filters_snapshot or {}),
            corpus_snapshot=dict(row.corpus_snapshot or {}),
            method_results=dict(row.method_results or {}),
            created_at=row.created_at,
            labels=[
                LiveComparisonLabelRecord(
                    chunk_id=lbl.chunk_id,
                    document_id=lbl.document_id,
                    relevance_grade=int(lbl.relevance_grade),
                    notes=lbl.notes,
                    created_at=lbl.created_at,
                    updated_at=lbl.updated_at,
                )
                for lbl in row.labels
            ],
        )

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
        orm = LiveSearchComparison(
            query_text=query_text,
            top_k=top_k,
            candidate_k=candidate_k,
            rrf_k=rrf_k,
            filters_snapshot=filters_snapshot,
            corpus_snapshot=corpus_snapshot,
            method_results=method_results,
        )
        self.db.add(orm)
        self.db.commit()
        return self.get_comparison(orm.id) or self._to_record(orm)

    def get_comparison(self, comparison_id: uuid.UUID) -> LiveComparisonRecord | None:
        stmt = (
            select(LiveSearchComparison)
            .options(selectinload(LiveSearchComparison.labels))
            .where(LiveSearchComparison.id == comparison_id)
        )
        row = self.db.execute(stmt).scalar_one_or_none()
        return self._to_record(row) if row is not None else None

    def list_comparisons(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[LiveComparisonRecord]:
        stmt = (
            select(LiveSearchComparison)
            .options(selectinload(LiveSearchComparison.labels))
            .order_by(LiveSearchComparison.created_at.desc())
            .offset(max(0, offset))
            .limit(max(1, min(limit, 200)))
        )
        rows = self.db.execute(stmt).scalars().all()
        return [self._to_record(r) for r in rows]

    def delete_comparison(self, comparison_id: uuid.UUID) -> bool:
        row = self.db.execute(
            select(LiveSearchComparison).where(LiveSearchComparison.id == comparison_id)
        ).scalar_one_or_none()
        if row is None:
            return False
        self.db.delete(row)
        self.db.commit()
        return True

    def upsert_label(
        self,
        *,
        comparison_id: uuid.UUID,
        chunk_id: uuid.UUID,
        document_id: uuid.UUID,
        relevance_grade: int,
        notes: str | None = None,
    ) -> LiveComparisonRecord | None:
        comp = self.db.execute(
            select(LiveSearchComparison).where(LiveSearchComparison.id == comparison_id)
        ).scalar_one_or_none()
        if comp is None:
            return None

        validate_relevance_grade(relevance_grade)
        existing = self.db.execute(
            select(LiveComparisonRelevanceLabel).where(
                LiveComparisonRelevanceLabel.comparison_id == comparison_id,
                LiveComparisonRelevanceLabel.chunk_id == chunk_id,
            )
        ).scalar_one_or_none()
        if existing is None:
            self.db.add(
                LiveComparisonRelevanceLabel(
                    comparison_id=comparison_id,
                    chunk_id=chunk_id,
                    document_id=document_id,
                    relevance_grade=int(relevance_grade),
                    notes=notes,
                )
            )
        else:
            existing.document_id = document_id
            existing.relevance_grade = int(relevance_grade)
            existing.notes = notes
        self.db.commit()
        return self.get_comparison(comparison_id)

    def delete_label(
        self,
        *,
        comparison_id: uuid.UUID,
        chunk_id: uuid.UUID,
    ) -> LiveComparisonRecord | None:
        comp = self.db.execute(
            select(LiveSearchComparison).where(LiveSearchComparison.id == comparison_id)
        ).scalar_one_or_none()
        if comp is None:
            return None

        existing = self.db.execute(
            select(LiveComparisonRelevanceLabel).where(
                LiveComparisonRelevanceLabel.comparison_id == comparison_id,
                LiveComparisonRelevanceLabel.chunk_id == chunk_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            self.db.delete(existing)
            self.db.commit()
        return self.get_comparison(comparison_id)
