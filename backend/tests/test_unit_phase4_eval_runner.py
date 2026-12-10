"""Phase 4 tests for the sequential 4-configuration retrieval benchmark execution engine."""

from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

import pytest

from app.core.exceptions import AppError
from app.services.evaluation.datasets import EvaluationDatasetService, InMemoryDatasetStore
from app.services.evaluation.runner import (
    BENCHMARK_CONFIGURATIONS,
    InMemoryBenchmarkStore,
    RetrievalBenchmarkRunner,
)
from app.services.retrieval.models import RetrievalResponse, RetrievedChunk


def _hit(chunk_id: uuid.UUID, doc_id: uuid.UUID, rank_score: float, matched_by: list[str]) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=doc_id,
        source_id=uuid.uuid4(),
        file_name="policy.pdf",
        file_path="C:/docs/policy.pdf",
        file_extension=".pdf",
        chunk_index=0,
        content="Sample indexed excerpt text for evaluation benchmark.",
        token_count=10,
        page_number=1,
        section_heading="Policy",
        file_modified_at=datetime.now(timezone.utc),
        final_score=rank_score,
        matched_by=matched_by,
    )


class FakeDb:
    def __init__(self, doc_ids: list[uuid.UUID]) -> None:
        self._doc_ids = doc_ids

    def execute(self, stmt):
        return SimpleNamespace(
            scalar_one=lambda: len(self._doc_ids),
            scalars=lambda: SimpleNamespace(all=lambda: list(self._doc_ids)),
        )


def test_four_config_benchmark_warmup_isolation_repetitions_and_baseline_deltas() -> None:
    ds_svc = EvaluationDatasetService(store=InMemoryDatasetStore())
    ds = ds_svc.create_dataset(name="Phase 4 Matrix Set")
    doc_id = uuid.uuid4()
    c_rel = uuid.uuid4()
    c_irr = uuid.uuid4()

    q1 = ds_svc.add_query(ds.id, query_text="MFA rotation window", category="exact_keyword")
    ds_svc.upsert_relevance_label(ds.id, q1.id, chunk_id=c_rel, document_id=doc_id, relevance_grade=3)

    q2 = ds_svc.add_query(ds.id, query_text="Cafeteria hours today", category="unanswerable")

    # Unverified suggested query MUST be ignored cleanly by runner
    ds_svc.add_query(
        ds.id,
        query_text="Suggested unverified question?",
        category="semantic_paraphrased",
        source="suggested",
    )

    call_log: list[tuple[str, bool, str]] = []

    def fake_search(db, query, *, mode, top_k, candidate_k, use_reranker, rrf_k, filters, embedder, reranker):
        call_log.append((mode, use_reranker, query))
        # Config B performs better than C on purpose here to confirm negative deltas aren't hidden!
        if mode == "keyword":
            hits = [_hit(c_irr, doc_id, 0.8, ["keyword"]), _hit(c_rel, doc_id, 0.5, ["keyword"])]
        elif mode == "semantic":
            hits = [_hit(c_rel, doc_id, 0.9, ["semantic"])]
        elif mode == "hybrid" and not use_reranker:
            hits = [_hit(c_irr, doc_id, 0.7, ["keyword"]), _hit(c_irr, doc_id, 0.6, ["semantic"]), _hit(c_rel, doc_id, 0.4, ["semantic"])]
        else:
            hits = [_hit(c_rel, doc_id, 4.1, ["keyword", "semantic"])]
        return RetrievalResponse(
            query=query,
            mode=mode,
            reranked=use_reranker,
            latency_ms=1,
            keyword_candidates=1,
            semantic_candidates=1,
            hits=hits,
        )

    runner = RetrievalBenchmarkRunner(
        dataset_service=ds_svc,
        benchmark_store=InMemoryBenchmarkStore(),
        search_fn=fake_search,
    )
    fake_emb = SimpleNamespace(embed_query=lambda q: [0.0] * 384)
    fake_rerank = SimpleNamespace(rerank=lambda q, h, **k: h)
    progress_updates: list[tuple[int, int]] = []

    run = runner.run_benchmark(
        FakeDb([doc_id]),  # type: ignore[arg-type]
        dataset_id=ds.id,
        selected_configs=["A", "B", "C", "D"],
        top_k=10,
        candidate_k=25,
        rrf_k=60,
        repetitions=3,
        warmup_enabled=True,
        embedder=fake_emb,
        reranker=fake_rerank,
        progress_callback=lambda p: progress_updates.append((p.completed_steps, p.total_steps)),
    )

    assert run.status == "completed"
    assert run.total_queries == 2  # Only verified queries executed
    assert run.eligible_queries == 1
    assert run.unanswerable_queries == 1
    assert len(run.warmup_latencies_ms) == 4
    # 4 warmup + (4 configs * 2 queries * 3 repetitions) = 28 calls
    assert len(call_log) == 28
    assert run.progress.completed_steps == 8
    assert run.progress.percent_complete == 100.0
    assert len(progress_updates) > 0

    # Latency summary reflects 2 queries * 3 repetitions = 6 measured samples per config
    assert run.config_summaries["A"].latency.sample_count == 6
    assert run.config_summaries["D"].cutoff_metrics[1].mrr == pytest.approx(1.0)
    assert run.config_summaries["A"].cutoff_metrics[1].mrr == pytest.approx(0.0)
    assert run.config_summaries["A"].cutoff_metrics[5].mrr == pytest.approx(0.5)

    # Config C retrieved [c_irr, c_irr, c_rel] -> deduplicates duplicate c_irr -> c_rel at rank 2 (RR=0.5) vs B RR=1.0 -> negative delta!
    c_deltas = run.baseline_deltas["C"]
    mrr_vs_sem = next(
        d for d in c_deltas if d.baseline_name == "semantic_baseline_B" and d.metric_name == "mrr" and d.cutoff_k == 5
    )
    assert mrr_vs_sem.relative_pct_change == pytest.approx(-50.0)

    # Only 1 eligible query (< 10) -> paired CIs must be absent/empty
    assert run.paired_confidence_intervals == {}


def test_benchmark_cancellation_and_per_query_error_isolation() -> None:
    ds_svc = EvaluationDatasetService(store=InMemoryDatasetStore())
    ds = ds_svc.create_dataset(name="Cancel & Error Set")
    doc_id = uuid.uuid4()
    c1 = uuid.uuid4()

    q1 = ds_svc.add_query(ds.id, query_text="first query", category="exact_keyword")
    ds_svc.upsert_relevance_label(ds.id, q1.id, chunk_id=c1, document_id=doc_id, relevance_grade=2)
    q2 = ds_svc.add_query(ds.id, query_text="failing query", category="technical")
    ds_svc.upsert_relevance_label(ds.id, q2.id, chunk_id=c1, document_id=doc_id, relevance_grade=2)

    def flaky_search(db, query, **kwargs):
        if "failing" in query:
            raise RuntimeError("Simulated DB FTS error")
        return RetrievalResponse(
            query=query,
            mode="keyword",
            reranked=False,
            latency_ms=1,
            keyword_candidates=1,
            semantic_candidates=0,
            hits=[_hit(c1, doc_id, 0.9, ["keyword"])],
        )

    runner = RetrievalBenchmarkRunner(
        dataset_service=ds_svc,
        benchmark_store=InMemoryBenchmarkStore(),
        search_fn=flaky_search,
    )

    run_err = runner.run_benchmark(
        FakeDb([doc_id]),  # type: ignore[arg-type]
        dataset_id=ds.id,
        selected_configs=["A"],
        repetitions=2,
        warmup_enabled=False,
    )
    assert run_err.status == "completed"
    assert run_err.config_summaries["A"].failed_queries == 1
    assert run_err.config_summaries["A"].eligible_queries == 1
    assert any("Simulated DB FTS error" in err for err in run_err.errors)

    # Cooperative cancellation before second query stops cleanly
    steps_seen = {"n": 0}

    def cancel_after_one() -> bool:
        return steps_seen["n"] >= 1

    def cancel_search(db, query, **kwargs):
        steps_seen["n"] += 1
        return RetrievalResponse(
            query=query,
            mode="keyword",
            reranked=False,
            latency_ms=1,
            keyword_candidates=1,
            semantic_candidates=0,
            hits=[],
        )

    runner_cancel = RetrievalBenchmarkRunner(
        dataset_service=ds_svc,
        benchmark_store=InMemoryBenchmarkStore(),
        search_fn=cancel_search,
    )
    cancelled_run = runner_cancel.run_benchmark(
        FakeDb([doc_id]),  # type: ignore[arg-type]
        dataset_id=ds.id,
        selected_configs=["A"],
        repetitions=1,
        warmup_enabled=False,
        is_cancelled=cancel_after_one,
    )
    assert cancelled_run.status == "cancelled"
    assert len(cancelled_run.query_results) == 1

    # Invalid configuration code rejected cleanly
    with pytest.raises(AppError, match="Invalid benchmark configuration"):
        runner.run_benchmark(
            FakeDb([doc_id]),  # type: ignore[arg-type]
            dataset_id=ds.id,
            selected_configs=["Z"],
        )
    assert set(BENCHMARK_CONFIGURATIONS.keys()) == {"A", "B", "C", "D"}
