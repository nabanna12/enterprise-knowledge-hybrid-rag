"""Phase 5 database integration tests for evaluation ORM tables, migration, and SQL stores."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import inspect

from app.database import SessionLocal, engine
from app.repositories.evaluation import SqlBenchmarkStore, SqlEvaluationDatasetStore
from app.services.evaluation.datasets import EvaluationDatasetService
from app.services.evaluation.runner import RetrievalBenchmarkRunner
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk

EXPECTED_EVAL_TABLES = {
    "evaluation_datasets",
    "evaluation_queries",
    "evaluation_relevance_labels",
    "benchmark_runs",
    "benchmark_configurations",
    "benchmark_query_results",
    "benchmark_metric_summaries",
}


def test_eval_tables_exist_and_sql_stores_roundtrip_cleanly() -> None:
    existing_tables = set(inspect(engine).get_table_names())
    missing = EXPECTED_EVAL_TABLES - existing_tables
    assert not missing, f"Missing evaluation tables: {missing}"

    db = SessionLocal()
    created_ds_id: uuid.UUID | None = None
    created_run_id: uuid.UUID | None = None
    try:
        ds_store = SqlEvaluationDatasetStore(db)
        ds_svc = EvaluationDatasetService(store=ds_store)

        unique_name = f"Phase5 Eval Persistence Test {uuid.uuid4().hex[:8]}"
        ds = ds_svc.create_dataset(name=unique_name, description="SQL persistence roundtrip check")
        created_ds_id = ds.id

        # Use an arbitrary UUID simulating a deleted or missing document ID safely
        missing_doc_id = uuid.uuid4()
        c_rel = uuid.uuid4()
        c_other = uuid.uuid4()

        q1 = ds_svc.add_query(ds.id, query_text="MFA enforcement window", category="exact_keyword")
        ds_svc.upsert_relevance_label(
            ds.id,
            q1.id,
            chunk_id=c_rel,
            document_id=missing_doc_id,
            relevance_grade=3,
            notes="Direct MFA match",
        )
        q2 = ds_svc.add_query(ds.id, query_text="Cafeteria menu for Friday", category="unanswerable")

        # Re-read fresh from DB session
        reloaded_ds = ds_svc.get_dataset(ds.id)
        assert reloaded_ds.version == 4
        assert len(reloaded_ds.queries) == 2
        assert reloaded_ds.queries[0].relevance_grade_map()[c_rel] == 3
        assert q2.is_unanswerable is True

        # Persist a full benchmark run through SqlBenchmarkStore
        def fake_search(session, query, *, mode, top_k, candidate_k, use_reranker, rrf_k, filters, embedder, reranker):
            hit_chunk = c_rel if mode == "hybrid" else c_other
            return RetrievalResponse(
                query=query,
                mode=mode,
                reranked=use_reranker,
                latency_ms=1,
                keyword_candidates=1,
                semantic_candidates=1,
                hits=[
                    RetrievedChunk(
                        chunk_id=hit_chunk,
                        document_id=missing_doc_id,
                        source_id=uuid.uuid4(),
                        file_name="missing_deleted.pdf",
                        file_path="C:/docs/missing_deleted.pdf",
                        file_extension=".pdf",
                        chunk_index=0,
                        content="MFA enforcement excerpt",
                        token_count=6,
                        page_number=1,
                        section_heading="Security",
                        file_modified_at=datetime.now(timezone.utc),
                        final_score=0.91,
                        matched_by=[mode],
                    )
                ],
            )

        bench_store = SqlBenchmarkStore(db)
        runner = RetrievalBenchmarkRunner(
            dataset_service=ds_svc,
            benchmark_store=bench_store,
            search_fn=fake_search,
        )
        run = runner.run_benchmark(
            db,
            dataset_id=ds.id,
            selected_configs=["A", "B", "C", "D"],
            repetitions=2,
            warmup_enabled=False,
            require_non_empty_corpus=False,
            embedder=object(),  # type: ignore[arg-type]
            reranker=object(),  # type: ignore[arg-type]
        )
        created_run_id = run.id

        # Reload run cleanly from PostgreSQL
        reloaded_run = bench_store.get(run.id)
        assert reloaded_run is not None
        assert reloaded_run.status == "completed"
        assert reloaded_run.dataset_name == unique_name
        assert set(reloaded_run.config_summaries.keys()) == {"A", "B", "C", "D"}
        assert reloaded_run.config_summaries["C"].cutoff_metrics[5].mrr == 1.0
        assert reloaded_run.config_summaries["A"].cutoff_metrics[5].mrr == 0.0
        assert len(reloaded_run.query_results) == 8  # 4 configs * 2 queries
        assert "exact_keyword" in reloaded_run.config_summaries["C"].category_metrics

        listed = bench_store.list_all(dataset_id=ds.id)
        assert any(r.id == run.id for r in listed)
    finally:
        # Clean up test records cleanly without altering user tables
        if created_run_id is not None:
            from app.models.evaluation import BenchmarkRun

            orm_run = db.get(BenchmarkRun, created_run_id)
            if orm_run is not None:
                db.delete(orm_run)
                db.commit()
        if created_ds_id is not None:
            SqlEvaluationDatasetStore(db).delete(created_ds_id)
        db.close()
