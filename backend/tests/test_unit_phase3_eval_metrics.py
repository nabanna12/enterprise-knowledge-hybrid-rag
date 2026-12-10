"""Phase 3 tests verifying IR metrics against hand-calculated examples and edge cases."""

import math
import uuid

import pytest

from app.services.evaluation.metrics import (
    aggregate_configuration_metrics,
    average_precision_at_k,
    compute_baseline_delta,
    deduplicate_chunk_ids,
    evaluate_single_query,
    f1_at_k,
    hit_rate_at_k,
    ndcg_at_k,
    paired_bootstrap_ci,
    precision_at_k,
    recall_at_k,
    reciprocal_rank_at_k,
    summarize_latencies,
)


def test_hand_verified_ir_metrics_across_cutoffs() -> None:
    """Verify P@K, R@K, F1@K, RR@K, AP@K, nDCG@K, Hit@K against manual calculations.

    Setup:
        Ground truth:
            c1 -> grade 3 (Highly relevant)
            c2 -> grade 2 (Relevant)
            c3 -> grade 1 (Partially relevant)
            Total known relevant = 3.
        Retrieved ranked list (length 5):
            rank 1: d1 (grade 0)
            rank 2: c2 (grade 2)
            rank 3: c1 (grade 3)
            rank 4: d2 (grade 0)
            rank 5: c3 (grade 1)
    """
    c1, c2, c3, d1, d2 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    grades = {c1: 3, c2: 2, c3: 1, d2: 0}
    retrieved = [d1, c2, c1, d2, c3]

    qm = evaluate_single_query(
        query_id=uuid.uuid4(),
        category="technical",
        retrieved_chunk_ids=retrieved,
        relevance_grades=grades,
        latency_ms=14.25,
    )

    assert qm.eligible_for_ranking_metrics is True
    assert qm.total_relevant_count == 3

    # @1: [d1] -> P=0, R=0, F1=0, RR=0, AP=0, nDCG=0, Hit=0
    m1 = qm.cutoffs[1]
    assert m1.precision == 0.0
    assert m1.recall == 0.0
    assert m1.f1 == 0.0
    assert m1.reciprocal_rank == 0.0
    assert m1.average_precision == 0.0
    assert m1.ndcg == 0.0
    assert m1.hit == 0.0

    # @3: [d1, c2, c1] -> 2 relevant in top 3
    # P@3 = 2/3, R@3 = 2/3, F1@3 = 2/3, RR@3 = 1/2
    # AP@3 = ((1/2) + (2/3)) / 3 = (7/6) / 3 = 7/18
    # DCG@3 = (2^2 - 1)/log2(3) + (2^3 - 1)/log2(4) = 3/log2(3) + 7/2
    # IDCG@3 = 7/log2(2) + 3/log2(3) + 1/log2(4) = 7 + 3/log2(3) + 0.5
    m3 = qm.cutoffs[3]
    assert m3.precision == pytest.approx(2.0 / 3.0)
    assert m3.recall == pytest.approx(2.0 / 3.0)
    assert m3.f1 == pytest.approx(2.0 / 3.0)
    assert m3.reciprocal_rank == pytest.approx(0.5)
    assert m3.average_precision == pytest.approx(7.0 / 18.0)
    dcg3 = (3.0 / math.log2(3)) + (7.0 / 2.0)
    idcg3 = 7.0 + (3.0 / math.log2(3)) + 0.5
    assert m3.ndcg == pytest.approx(dcg3 / idcg3)
    assert m3.hit == 1.0

    # @5: all 3 relevant found (at ranks 2, 3, 5)
    # P@5 = 3/5, R@5 = 3/3 = 1.0, F1@5 = 2*0.6*1.0/1.6 = 0.75
    # AP@5 = ((1/2) + (2/3) + (3/5)) / 3 = (53/30)/3 = 53/90
    m5 = qm.cutoffs[5]
    assert m5.precision == pytest.approx(0.6)
    assert m5.recall == pytest.approx(1.0)
    assert m5.f1 == pytest.approx(0.75)
    assert m5.average_precision == pytest.approx(53.0 / 90.0)

    # @10: P@10 uses denominator K=10 (3/10 = 0.3), R@10 = 1.0
    m10 = qm.cutoffs[10]
    assert m10.precision == pytest.approx(0.3)
    assert m10.recall == pytest.approx(1.0)


def test_edge_cases_duplicates_empty_zero_relevant_and_unanswerable() -> None:
    c1, c2 = uuid.uuid4(), uuid.uuid4()
    rel = {c1, c2}

    # Duplicate retrieved chunks must deduplicate before scoring so P@5 != inflated
    dup_list = [c1, c1, c1, c2, c1]
    assert deduplicate_chunk_ids(dup_list) == [c1, c2]
    assert precision_at_k(dup_list, rel, 5) == pytest.approx(2.0 / 5.0)
    assert recall_at_k(dup_list, rel, 5) == pytest.approx(1.0)
    assert reciprocal_rank_at_k(dup_list, rel, 5) == pytest.approx(1.0)
    assert average_precision_at_k(dup_list, rel, 5) == pytest.approx(1.0)

    # Empty retrieval & zero denominators behave safely
    assert precision_at_k([], rel, 5) == 0.0
    assert recall_at_k([], rel, 5) == 0.0
    assert f1_at_k(0.0, 0.0) == 0.0
    assert hit_rate_at_k([], rel, 5) == 0.0
    assert ndcg_at_k([c1], {}, 5) == 0.0

    # Unanswerable query + zero-relevant query excluded from ranking metric denominators
    q_elig = evaluate_single_query(
        query_id=uuid.uuid4(),
        category="exact_keyword",
        retrieved_chunk_ids=[c1, c1],
        relevance_grades={c1: 3},
        latency_ms=10.0,
    )
    q_unans_empty = evaluate_single_query(
        query_id=uuid.uuid4(),
        category="unanswerable",
        retrieved_chunk_ids=[],
        relevance_grades={},
        latency_ms=4.0,
        is_unanswerable=True,
    )
    q_zero_rel = evaluate_single_query(
        query_id=uuid.uuid4(),
        category="semantic_paraphrased",
        retrieved_chunk_ids=[c2],
        relevance_grades={},
        latency_ms=8.0,
        is_unanswerable=False,
    )

    assert q_elig.duplicate_retrieved_count == 1
    assert q_unans_empty.eligible_for_ranking_metrics is False
    assert q_zero_rel.eligible_for_ranking_metrics is False

    summary = aggregate_configuration_metrics(
        config_code="A",
        query_metrics=[q_elig, q_unans_empty, q_zero_rel],
    )
    assert summary.total_queries == 3
    assert summary.eligible_queries == 1
    assert summary.unanswerable_queries == 1
    assert summary.zero_relevant_queries == 1
    assert summary.unanswerable_empty_retrieval_count == 1
    # MRR@5 reflects ONLY q_elig (1.0), NOT diluted to 1/3 by unanswerable/unlabeled queries
    assert summary.cutoff_metrics[5].mrr == pytest.approx(1.0)
    assert summary.cutoff_metrics[5].precision == pytest.approx(0.2)


def test_latency_baseline_deltas_and_paired_bootstrap_guardrails() -> None:
    lat = summarize_latencies([10.0, 20.0, 30.0, 40.0, 100.0])
    assert lat.sample_count == 5
    assert lat.mean_ms == 40.0
    assert lat.median_ms == 30.0
    assert lat.min_ms == 10.0
    assert lat.max_ms == 100.0
    # 0.95 * (5 - 1) = 3.8 => 0.2 * 40 + 0.8 * 100 = 88.0
    assert lat.p95_ms == pytest.approx(88.0)

    assert summarize_latencies([]).sample_count == 0

    # Relative % improvement vs percentage-point difference & negative regressions preserved
    gain = compute_baseline_delta(
        baseline_name="keyword",
        metric_name="mrr",
        baseline_value=0.50,
        candidate_value=0.60,
        cutoff_k=5,
        is_percentage_metric=True,
    )
    assert gain.percentage_point_diff == pytest.approx(10.0)
    assert gain.relative_pct_change == pytest.approx(20.0)

    regression = compute_baseline_delta(
        baseline_name="semantic",
        metric_name="ndcg",
        baseline_value=0.80,
        candidate_value=0.72,
        cutoff_k=5,
        is_percentage_metric=True,
    )
    assert regression.percentage_point_diff == pytest.approx(-8.0)
    assert regression.relative_pct_change == pytest.approx(-10.0)

    # Zero baseline safely returns None relative % without ZeroDivisionError
    zero_base = compute_baseline_delta(
        baseline_name="keyword",
        metric_name="recall",
        baseline_value=0.0,
        candidate_value=0.4,
    )
    assert zero_base.relative_pct_change is None

    # Paired bootstrap requires >= 10 eligible queries
    assert (
        paired_bootstrap_ci(
            baseline_scores=[0.5] * 9,
            candidate_scores=[0.8] * 9,
            metric_name="mrr",
            cutoff_k=5,
        )
        is None
    )

    ci = paired_bootstrap_ci(
        baseline_scores=[0.30, 0.40, 0.35, 0.45, 0.50, 0.40, 0.30, 0.50, 0.45, 0.35],
        candidate_scores=[0.70, 0.80, 0.75, 0.85, 0.90, 0.80, 0.70, 0.90, 0.85, 0.75],
        metric_name="ndcg",
        cutoff_k=5,
        n_bootstrap=500,
    )
    assert ci is not None
    assert ci.mean_diff == pytest.approx(0.40)
    assert ci.ci_lower > 0.0
    assert ci.statistically_significant is True
