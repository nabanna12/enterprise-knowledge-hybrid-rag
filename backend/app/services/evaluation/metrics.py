"""Deterministic Information Retrieval (IR) evaluation metrics across K cutoffs."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import math
import random
from statistics import median
import uuid

EVALUATION_CUTOFFS: tuple[int, ...] = (1, 3, 5, 10)
DEFAULT_BOOTSTRAP_SAMPLES = 2000
MIN_PAIRED_BOOTSTRAP_QUERIES = 10


def deduplicate_chunk_ids(retrieved_chunk_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    """Preserve rank order while removing duplicate retrieved chunk IDs after first occurrence."""
    seen: set[uuid.UUID] = set()
    unique: list[uuid.UUID] = []
    for cid in retrieved_chunk_ids:
        if cid not in seen:
            seen.add(cid)
            unique.append(cid)
    return unique


def _positive_relevant_set(
    relevance_grades: Mapping[uuid.UUID, int],
    *,
    binary_threshold: int = 1,
) -> set[uuid.UUID]:
    return {cid for cid, grade in relevance_grades.items() if grade >= binary_threshold}


def precision_at_k(
    retrieved_chunk_ids: Sequence[uuid.UUID],
    relevant_chunk_ids: set[uuid.UUID],
    k: int,
) -> float:
    """Compute Precision@K = |Retrieved[:K] ∩ Relevant| / K (binary relevance)."""
    if k <= 0:
        return 0.0
    unique = deduplicate_chunk_ids(retrieved_chunk_ids)[:k]
    if not relevant_chunk_ids:
        return 0.0
    hits = sum(1 for cid in unique if cid in relevant_chunk_ids)
    return hits / float(k)


def recall_at_k(
    retrieved_chunk_ids: Sequence[uuid.UUID],
    relevant_chunk_ids: set[uuid.UUID],
    k: int,
) -> float:
    """Compute Recall@K using the full ground-truth relevant set as denominator."""
    if k <= 0 or not relevant_chunk_ids:
        return 0.0
    unique = deduplicate_chunk_ids(retrieved_chunk_ids)[:k]
    hits = sum(1 for cid in unique if cid in relevant_chunk_ids)
    return hits / float(len(relevant_chunk_ids))


def f1_at_k(precision: float, recall: float) -> float:
    """Compute harmonic mean F1 = 2 * P * R / (P + R) safely."""
    denom = precision + recall
    if denom <= 0.0:
        return 0.0
    return (2.0 * precision * recall) / denom


def reciprocal_rank_at_k(
    retrieved_chunk_ids: Sequence[uuid.UUID],
    relevant_chunk_ids: set[uuid.UUID],
    k: int,
) -> float:
    """Compute Reciprocal Rank@K of the first relevant chunk within top K."""
    if k <= 0 or not relevant_chunk_ids:
        return 0.0
    unique = deduplicate_chunk_ids(retrieved_chunk_ids)[:k]
    for rank, cid in enumerate(unique, start=1):
        if cid in relevant_chunk_ids:
            return 1.0 / float(rank)
    return 0.0


def average_precision_at_k(
    retrieved_chunk_ids: Sequence[uuid.UUID],
    relevant_chunk_ids: set[uuid.UUID],
    k: int,
) -> float:
    """Compute Average Precision@K using |Relevant| as denominator.

    Convention documented for reporting:
        AP@K = (1 / |Relevant|) * sum_{i=1..min(K, |Retrieved|)} (Precision@i * rel(i))
    where |Relevant| is the complete known relevant set for the query (yielding AP@K in [0, 1]).
    """
    if k <= 0 or not relevant_chunk_ids:
        return 0.0
    unique = deduplicate_chunk_ids(retrieved_chunk_ids)[:k]
    relevant_seen = 0
    precision_sum = 0.0
    for rank, cid in enumerate(unique, start=1):
        if cid in relevant_chunk_ids:
            relevant_seen += 1
            precision_sum += relevant_seen / float(rank)
    return precision_sum / float(len(relevant_chunk_ids))


def ndcg_at_k(
    retrieved_chunk_ids: Sequence[uuid.UUID],
    relevance_grades: Mapping[uuid.UUID, int],
    k: int,
) -> float:
    """Compute graded Normalized Discounted Cumulative Gain (nDCG@K) for grades 0..3.

    Uses exponential gain `(2**rel - 1) / log2(rank + 1)` and normalizes against
    ideal DCG over all positively graded chunks (`grade > 0`) sorted descending up to K.
    """
    if k <= 0:
        return 0.0
    positive_grades = sorted((int(g) for g in relevance_grades.values() if g > 0), reverse=True)
    if not positive_grades:
        return 0.0

    idcg = sum(
        ((2**grade) - 1) / math.log2(rank + 1)
        for rank, grade in enumerate(positive_grades[:k], start=1)
    )
    if idcg <= 0.0:
        return 0.0

    unique = deduplicate_chunk_ids(retrieved_chunk_ids)[:k]
    dcg = 0.0
    for rank, cid in enumerate(unique, start=1):
        grade = max(0, int(relevance_grades.get(cid, 0)))
        if grade > 0:
            dcg += ((2**grade) - 1) / math.log2(rank + 1)
    return dcg / idcg


def hit_rate_at_k(
    retrieved_chunk_ids: Sequence[uuid.UUID],
    relevant_chunk_ids: set[uuid.UUID],
    k: int,
) -> float:
    """Compute binary Hit@K (1.0 if at least one relevant chunk appears in top K, else 0.0)."""
    if k <= 0 or not relevant_chunk_ids:
        return 0.0
    unique = deduplicate_chunk_ids(retrieved_chunk_ids)[:k]
    return 1.0 if any(cid in relevant_chunk_ids for cid in unique) else 0.0


@dataclass(slots=True)
class QueryCutoffMetrics:
    """Single-query retrieval effectiveness scores at cutoff K."""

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


@dataclass(slots=True)
class QueryEvaluationMetrics:
    """Complete per-query metrics across cutoffs plus eligibility classification."""

    query_id: uuid.UUID
    category: str
    is_unanswerable: bool
    eligible_for_ranking_metrics: bool
    total_relevant_count: int
    deduplicated_retrieved_count: int
    duplicate_retrieved_count: int
    latency_ms: float
    cutoffs: dict[int, QueryCutoffMetrics] = field(default_factory=dict)


@dataclass(slots=True)
class LatencySummary:
    """Aggregated retrieval latency distribution in high-resolution milliseconds."""

    sample_count: int
    mean_ms: float
    median_ms: float
    p95_ms: float
    min_ms: float
    max_ms: float


@dataclass(slots=True)
class CutoffAggregateMetrics:
    """Mean IR effectiveness metrics at a specific cutoff K across eligible queries."""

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


@dataclass(slots=True)
class BaselineComparisonDelta:
    """Relative percentage improvement & absolute percentage-point change vs a baseline."""

    baseline_name: str
    metric_name: str
    cutoff_k: int | None
    baseline_value: float
    candidate_value: float
    absolute_diff: float
    percentage_point_diff: float | None
    relative_pct_change: float | None


@dataclass(slots=True)
class PairedBootstrapCI:
    """Paired bootstrap 95% confidence interval for two configurations over paired queries."""

    metric_name: str
    cutoff_k: int
    n_queries: int
    n_bootstrap: int
    mean_diff: float
    ci_lower: float
    ci_upper: float
    statistically_significant: bool


@dataclass(slots=True)
class ConfigurationMetricSummary:
    """Full aggregate summary for a single benchmark configuration (A/B/C/D)."""

    config_code: str
    total_queries: int
    eligible_queries: int
    unanswerable_queries: int
    zero_relevant_queries: int
    unanswerable_empty_retrieval_count: int
    failed_queries: int
    cutoff_metrics: dict[int, CutoffAggregateMetrics]
    latency: LatencySummary
    category_metrics: dict[str, dict[int, CutoffAggregateMetrics]] = field(default_factory=dict)


def evaluate_single_query(
    *,
    query_id: uuid.UUID,
    category: str,
    retrieved_chunk_ids: Sequence[uuid.UUID],
    relevance_grades: Mapping[uuid.UUID, int],
    latency_ms: float,
    is_unanswerable: bool = False,
    binary_threshold: int = 1,
    cutoffs: Sequence[int] = EVALUATION_CUTOFFS,
) -> QueryEvaluationMetrics:
    """Evaluate one query against ground-truth graded chunk labels at cutoffs K."""
    unique_ids = deduplicate_chunk_ids(retrieved_chunk_ids)
    duplicate_count = max(0, len(retrieved_chunk_ids) - len(unique_ids))
    positive_relevant = (
        set()
        if is_unanswerable
        else _positive_relevant_set(relevance_grades, binary_threshold=binary_threshold)
    )
    eligible = (not is_unanswerable) and (len(positive_relevant) > 0)

    per_cutoff: dict[int, QueryCutoffMetrics] = {}
    for k in cutoffs:
        if not eligible:
            per_cutoff[k] = QueryCutoffMetrics(
                k=k,
                precision=0.0,
                recall=0.0,
                f1=0.0,
                reciprocal_rank=0.0,
                average_precision=0.0,
                ndcg=0.0,
                hit=0.0,
                success=0.0,
                relevant_retrieved_count=0,
                retrieved_count=min(len(unique_ids), k),
            )
            continue

        top_k_ids = unique_ids[:k]
        p = precision_at_k(unique_ids, positive_relevant, k)
        r = recall_at_k(unique_ids, positive_relevant, k)
        f1 = f1_at_k(p, r)
        rr = reciprocal_rank_at_k(unique_ids, positive_relevant, k)
        ap = average_precision_at_k(unique_ids, positive_relevant, k)
        ndcg = ndcg_at_k(unique_ids, relevance_grades, k)
        hit = hit_rate_at_k(unique_ids, positive_relevant, k)
        rel_retrieved = sum(1 for cid in top_k_ids if cid in positive_relevant)
        per_cutoff[k] = QueryCutoffMetrics(
            k=k,
            precision=p,
            recall=r,
            f1=f1,
            reciprocal_rank=rr,
            average_precision=ap,
            ndcg=ndcg,
            hit=hit,
            success=hit,
            relevant_retrieved_count=rel_retrieved,
            retrieved_count=len(top_k_ids),
        )

    return QueryEvaluationMetrics(
        query_id=query_id,
        category=category,
        is_unanswerable=is_unanswerable,
        eligible_for_ranking_metrics=eligible,
        total_relevant_count=len(positive_relevant),
        deduplicated_retrieved_count=len(unique_ids),
        duplicate_retrieved_count=duplicate_count,
        latency_ms=float(max(0.0, latency_ms)),
        cutoffs=per_cutoff,
    )


def summarize_latencies(latencies_ms: Sequence[float]) -> LatencySummary:
    """Compute Mean, Median, linear-interpolated P95, Min, and Max latencies in ms."""
    values = sorted(float(max(0.0, v)) for v in latencies_ms)
    n = len(values)
    if n == 0:
        return LatencySummary(
            sample_count=0,
            mean_ms=0.0,
            median_ms=0.0,
            p95_ms=0.0,
            min_ms=0.0,
            max_ms=0.0,
        )

    mean_val = sum(values) / float(n)
    med_val = float(median(values))
    if n == 1:
        p95_val = values[0]
    else:
        idx = 0.95 * (n - 1)
        lo = math.floor(idx)
        hi = math.ceil(idx)
        frac = idx - lo
        p95_val = values[lo] * (1.0 - frac) + values[hi] * frac

    return LatencySummary(
        sample_count=n,
        mean_ms=round(mean_val, 3),
        median_ms=round(med_val, 3),
        p95_ms=round(p95_val, 3),
        min_ms=round(values[0], 3),
        max_ms=round(values[-1], 3),
    )


def _aggregate_cutoff_subset(
    items: Sequence[QueryEvaluationMetrics],
    *,
    cutoffs: Sequence[int],
) -> dict[int, CutoffAggregateMetrics]:
    eligible = [item for item in items if item.eligible_for_ranking_metrics]
    n = len(eligible)
    out: dict[int, CutoffAggregateMetrics] = {}
    for k in cutoffs:
        if n == 0:
            out[k] = CutoffAggregateMetrics(
                k=k,
                eligible_queries=0,
                precision=0.0,
                recall=0.0,
                f1=0.0,
                mrr=0.0,
                map=0.0,
                ndcg=0.0,
                hit_rate=0.0,
                success_rate=0.0,
            )
            continue
        out[k] = CutoffAggregateMetrics(
            k=k,
            eligible_queries=n,
            precision=sum(item.cutoffs[k].precision for item in eligible) / float(n),
            recall=sum(item.cutoffs[k].recall for item in eligible) / float(n),
            f1=sum(item.cutoffs[k].f1 for item in eligible) / float(n),
            mrr=sum(item.cutoffs[k].reciprocal_rank for item in eligible) / float(n),
            map=sum(item.cutoffs[k].average_precision for item in eligible) / float(n),
            ndcg=sum(item.cutoffs[k].ndcg for item in eligible) / float(n),
            hit_rate=sum(item.cutoffs[k].hit for item in eligible) / float(n),
            success_rate=sum(item.cutoffs[k].success for item in eligible) / float(n),
        )
    return out


def aggregate_configuration_metrics(
    *,
    config_code: str,
    query_metrics: Sequence[QueryEvaluationMetrics],
    failed_queries: int = 0,
    cutoffs: Sequence[int] = EVALUATION_CUTOFFS,
) -> ConfigurationMetricSummary:
    """Aggregate per-query scores, categories, and latencies for one search configuration."""
    unanswerable = [item for item in query_metrics if item.is_unanswerable]
    zero_rel = [
        item
        for item in query_metrics
        if (not item.is_unanswerable) and item.total_relevant_count == 0
    ]
    eligible = [item for item in query_metrics if item.eligible_for_ranking_metrics]

    by_category: dict[str, list[QueryEvaluationMetrics]] = {}
    for item in query_metrics:
        by_category.setdefault(item.category, []).append(item)

    category_metrics = {
        cat: _aggregate_cutoff_subset(cat_items, cutoffs=cutoffs)
        for cat, cat_items in sorted(by_category.items())
    }

    return ConfigurationMetricSummary(
        config_code=config_code,
        total_queries=len(query_metrics),
        eligible_queries=len(eligible),
        unanswerable_queries=len(unanswerable),
        zero_relevant_queries=len(zero_rel),
        unanswerable_empty_retrieval_count=sum(
            1 for item in unanswerable if item.deduplicated_retrieved_count == 0
        ),
        failed_queries=failed_queries,
        cutoff_metrics=_aggregate_cutoff_subset(eligible, cutoffs=cutoffs),
        latency=summarize_latencies([item.latency_ms for item in query_metrics]),
        category_metrics=category_metrics,
    )


def compute_baseline_delta(
    *,
    baseline_name: str,
    metric_name: str,
    baseline_value: float,
    candidate_value: float,
    cutoff_k: int | None = None,
    is_percentage_metric: bool = True,
) -> BaselineComparisonDelta:
    """Compute both absolute/percentage-point delta and relative % change over a baseline."""
    abs_diff = candidate_value - baseline_value
    pp_diff = (abs_diff * 100.0) if is_percentage_metric else None
    rel_pct = ((abs_diff / baseline_value) * 100.0) if baseline_value > 0.0 else None
    return BaselineComparisonDelta(
        baseline_name=baseline_name,
        metric_name=metric_name,
        cutoff_k=cutoff_k,
        baseline_value=baseline_value,
        candidate_value=candidate_value,
        absolute_diff=abs_diff,
        percentage_point_diff=pp_diff,
        relative_pct_change=rel_pct,
    )


def paired_bootstrap_ci(
    *,
    baseline_scores: Sequence[float],
    candidate_scores: Sequence[float],
    metric_name: str,
    cutoff_k: int,
    n_bootstrap: int = DEFAULT_BOOTSTRAP_SAMPLES,
    seed: int = 42,
) -> PairedBootstrapCI | None:
    """Compute paired bootstrap 95% CI when sample size >= MIN_PAIRED_BOOTSTRAP_QUERIES.

    Returns None when paired query count is below MIN_PAIRED_BOOTSTRAP_QUERIES so tiny
    evaluation sets never claim statistical significance without adequate power.
    """
    if len(baseline_scores) != len(candidate_scores):
        raise ValueError("Paired bootstrap inputs must have identical query lengths.")
    n = len(baseline_scores)
    if n < MIN_PAIRED_BOOTSTRAP_QUERIES:
        return None

    diffs = [c - b for b, c in zip(baseline_scores, candidate_scores, strict=True)]
    observed_mean = sum(diffs) / float(n)
    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(n_bootstrap):
        sample = [diffs[rng.randrange(n)] for _ in range(n)]
        boot_means.append(sum(sample) / float(n))
    boot_means.sort()

    lo_idx = max(0, int(0.025 * (n_bootstrap - 1)))
    hi_idx = min(n_bootstrap - 1, int(0.975 * (n_bootstrap - 1)))
    ci_lo = boot_means[lo_idx]
    ci_hi = boot_means[hi_idx]
    significant = (ci_lo > 0.0 and ci_hi > 0.0) or (ci_lo < 0.0 and ci_hi < 0.0)

    return PairedBootstrapCI(
        metric_name=metric_name,
        cutoff_k=cutoff_k,
        n_queries=n,
        n_bootstrap=n_bootstrap,
        mean_diff=observed_mean,
        ci_lower=ci_lo,
        ci_upper=ci_hi,
        statistically_significant=significant,
    )
