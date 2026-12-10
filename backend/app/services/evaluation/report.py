"""Academic report generator (13-section PDF/Markdown) & 300-DPI vector PNG figures."""

from datetime import timezone
from typing import Any, Literal

import fitz

from app.core.exceptions import AppError
from app.services.evaluation.runner import BENCHMARK_CONFIGURATIONS, BenchmarkRunRecord

CONFIG_COLORS: dict[str, tuple[float, float, float]] = {
    "A": (0.39, 0.45, 0.55),  # Slate (#64748b)
    "B": (0.05, 0.65, 0.91),  # Sky (#0ea5e9)
    "C": (0.96, 0.62, 0.04),  # Amber (#f59e0b)
    "D": (0.06, 0.73, 0.51),  # Emerald (#10b981)
}

CONFIG_SHORT: dict[str, str] = {
    "A": "A: FTS Keyword",
    "B": "B: Semantic",
    "C": "C: Hybrid RRF",
    "D": "D: Hybrid+Rerank",
}

CATEGORY_LABELS: dict[str, str] = {
    "exact_keyword": "Exact Keyword",
    "semantic_paraphrased": "Semantic",
    "technical": "Technical",
    "multi_concept": "Multi-Concept",
}

LAT_COLORS: list[tuple[str, str, tuple[float, float, float]]] = [
    ("mean_ms", "Mean (ms)", (0.23, 0.51, 0.96)),
    ("median_ms", "Median (ms)", (0.08, 0.72, 0.65)),
    ("p95_ms", "P95 (ms)", (0.98, 0.45, 0.09)),
]


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "N/A"
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.1f}%"


def _fmt_pp(val: float | None) -> str:
    if val is None:
        return "N/A"
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.2f} pp"


def _analyze_outcomes(run: BenchmarkRunRecord, cutoff_k: int) -> dict[str, Any]:
    """Derive completely data-driven observations and honest regressions from measured summaries."""
    configs = [c for c in ("A", "B", "C", "D") if c in run.config_summaries]
    k_use = cutoff_k if all(cutoff_k in run.config_summaries[c].cutoff_metrics for c in configs) else (
        next(iter(run.config_summaries[configs[0]].cutoff_metrics.keys()), 5) if configs else 5
    )

    winners: dict[str, tuple[str, float]] = {}
    for metric in ("precision", "recall", "f1", "mrr", "map", "ndcg"):
        best_cfg = ""
        best_val = -1.0
        for c in configs:
            cm = run.config_summaries[c].cutoff_metrics.get(k_use)
            val = float(getattr(cm, metric, 0.0)) if cm else 0.0
            if val > best_val:
                best_val = val
                best_cfg = c
        if best_cfg:
            winners[metric] = (best_cfg, best_val)

    regressions: list[str] = []
    improvements: list[str] = []
    for cand in ("C", "D"):
        if cand not in run.config_summaries:
            continue
        for delta in run.baseline_deltas.get(cand, []):
            if delta.cutoff_k != k_use or delta.metric_name not in ("precision", "recall", "mrr", "ndcg"):
                continue
            base_short = "Keyword (A)" if delta.baseline_name == "keyword_baseline_A" else "Semantic (B)"
            cand_short = CONFIG_SHORT.get(cand, cand)
            if delta.absolute_diff < -1e-6:
                regressions.append(
                    f"{cand_short} underperformed {base_short} on {delta.metric_name.upper()}@{k_use} "
                    f"({delta.candidate_value:.4f} vs {delta.baseline_value:.4f}; "
                    f"{_fmt_pct(delta.relative_pct_change)}, {_fmt_pp(delta.percentage_point_diff)})."
                )
            elif delta.absolute_diff > 1e-6:
                improvements.append(
                    f"{cand_short} outperformed {base_short} on {delta.metric_name.upper()}@{k_use} "
                    f"({delta.candidate_value:.4f} vs {delta.baseline_value:.4f}; "
                    f"{_fmt_pct(delta.relative_pct_change)}, {_fmt_pp(delta.percentage_point_diff)})."
                )

    latency_notes: list[str] = []
    if "C" in run.config_summaries and "D" in run.config_summaries:
        lc = run.config_summaries["C"].latency.mean_ms
        ld = run.config_summaries["D"].latency.mean_ms
        diff = ld - lc
        overhead_pct = ((diff / lc) * 100.0) if lc > 0 else None
        latency_notes.append(
            f"Adding cross-encoder reranking (D) changed mean retrieval latency from {lc:.2f} ms to {ld:.2f} ms "
            f"({diff:+.2f} ms{f', {_fmt_pct(overhead_pct)}' if overhead_pct is not None else ''})."
        )

    return {
        "configs": configs,
        "cutoff_k": k_use,
        "winners": winners,
        "improvements": improvements,
        "regressions": regressions,
        "latency_notes": latency_notes,
    }


def _draw_legend(page: fitz.Page, x: float, y: float, items: list[tuple[str, tuple[float, float, float]]]) -> None:
    shape = page.new_shape()
    cx = x
    for label, color in items:
        rect = fitz.Rect(cx, y, cx + 10, y + 8)
        shape.draw_rect(rect)
        shape.finish(color=color, fill=color)
        page.insert_text((cx + 14, y + 7.5), label, fontsize=8.5, color=(0.2, 0.25, 0.33))
        cx += 14 + len(label) * 5.0 + 14
    shape.commit()


def _draw_figure_on_rect(
    page: fitz.Page,
    rect: fitz.Rect,
    *,
    run: BenchmarkRunRecord,
    figure_id: str,
    cutoff_k: int = 5,
    compare: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Render a crisp vector chart for Figures 1-7 into `rect` and return `(title, caption)`."""
    configs = [c for c in ("A", "B", "C", "D") if c in run.config_summaries]
    shape = page.new_shape()
    shape.draw_rect(rect)
    shape.finish(color=(0.82, 0.85, 0.90), fill=(1, 1, 1), width=0.8)
    shape.commit()

    margin_l = rect.x0 + 52
    margin_r = rect.x1 - 18
    margin_t = rect.y0 + 44
    margin_b = rect.y1 - 44
    plot_w = max(40.0, margin_r - margin_l)
    plot_h = max(40.0, margin_b - margin_t)

    if figure_id == "1":
        title = f"Figure 1: Precision@{cutoff_k}, Recall@{cutoff_k}, and F1@{cutoff_k} Across Configurations (n={run.eligible_queries})"
        caption = f"Normalized [0, 1] effectiveness comparison across Configs {', '.join(configs)} at K={cutoff_k} over n={run.eligible_queries} eligible queries."
        metrics = [("precision", f"P@{cutoff_k}"), ("recall", f"R@{cutoff_k}"), ("f1", f"F1@{cutoff_k}")]
        _draw_grouped_bars(page, margin_l, margin_t, plot_w, plot_h, configs, run, cutoff_k, metrics)
        _draw_legend(page, rect.x0 + 16, rect.y0 + 24, [(CONFIG_SHORT[c], CONFIG_COLORS[c]) for c in configs])
    elif figure_id == "2":
        title = f"Figure 2: Ranking Quality — MRR@{cutoff_k}, MAP@{cutoff_k}, nDCG@{cutoff_k} (n={run.eligible_queries})"
        caption = f"Rank-aware effectiveness comparison at K={cutoff_k} using MRR, MAP (|Relevant| denominator), and graded nDCG (0..3)."
        metrics = [("mrr", f"MRR@{cutoff_k}"), ("map", f"MAP@{cutoff_k}"), ("ndcg", f"nDCG@{cutoff_k}")]
        _draw_grouped_bars(page, margin_l, margin_t, plot_w, plot_h, configs, run, cutoff_k, metrics)
        _draw_legend(page, rect.x0 + 16, rect.y0 + 24, [(CONFIG_SHORT[c], CONFIG_COLORS[c]) for c in configs])
    elif figure_id == "3":
        title = f"Figure 3: Retrieval Latency (Mean, Median, P95 ms) — Repetitions={run.repetitions}"
        caption = "Measured retrieval-only execution time in milliseconds (isolated from warm-up pass and LLM generation)."
        _draw_latency_bars(page, margin_l, margin_t, plot_w, plot_h, configs, run)
        _draw_legend(page, rect.x0 + 16, rect.y0 + 24, [(lbl, col) for _, lbl, col in LAT_COLORS])
    elif figure_id == "4":
        title = f"Figure 4: Precision@K and Recall@K Curves for K = 1, 3, 5, 10 (n={run.eligible_queries})"
        caption = "Directly measured cutoff curve across K ∈ {1, 3, 5, 10} without interpolation."
        _draw_pr_curves(page, margin_l - 8, margin_t, plot_w + 8, plot_h, configs, run)
        _draw_legend(page, rect.x0 + 16, rect.y0 + 24, [(CONFIG_SHORT[c], CONFIG_COLORS[c]) for c in configs])
    elif figure_id == "5":
        title = f"Figure 5: Query Category Performance Comparison (nDCG@{cutoff_k})"
        caption = "Breakdown across answerable query categories showing category-specific sample sizes (unanswerable excluded)."
        _draw_category_bars(page, margin_l, margin_t, plot_w, plot_h, configs, run, cutoff_k)
        _draw_legend(page, rect.x0 + 16, rect.y0 + 24, [(CONFIG_SHORT[c], CONFIG_COLORS[c]) for c in configs])
    elif figure_id == "6":
        title = f"Figure 6: Relative Improvement (%) vs. Baselines at K={cutoff_k}"
        caption = "Relative % change of Hybrid (C/D) against Keyword (A) and Semantic (B) baselines; values < 0% denote regressions."
        _draw_relative_bars(page, margin_l, margin_t, plot_w, plot_h, run, cutoff_k)
        _draw_legend(
            page,
            rect.x0 + 16,
            rect.y0 + 24,
            [("vs Keyword Baseline (A)", (0.39, 0.40, 0.95)), ("vs Semantic Baseline (B)", (0.05, 0.65, 0.91))],
        )
    elif figure_id == "7":
        title = f"Figure 7: Historical Benchmark Comparison Across Runs (K={cutoff_k})"
        caption = "Chronological progression of nDCG@K and Mean Retrieval Latency across compared runs."
        _draw_historical_chart(page, margin_l, margin_t, plot_w, plot_h, configs, compare, cutoff_k)
        _draw_legend(page, rect.x0 + 16, rect.y0 + 24, [(CONFIG_SHORT[c], CONFIG_COLORS[c]) for c in configs])
    else:
        raise AppError(f"Unknown figure id '{figure_id}'. Expected 1..7.")

    page.insert_text((rect.x0 + 14, rect.y0 + 15), title, fontsize=10, color=(0.08, 0.12, 0.20))
    page.insert_text((rect.x0 + 14, rect.y1 - 8), caption[:118], fontsize=7.5, color=(0.35, 0.40, 0.48))
    return title, caption


def _draw_grouped_bars(
    page: fitz.Page,
    x0: float,
    y0: float,
    pw: float,
    ph: float,
    configs: list[str],
    run: BenchmarkRunRecord,
    cutoff_k: int,
    metrics: list[tuple[str, str]],
) -> None:
    shape = page.new_shape()
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = y0 + ph * (1.0 - tick)
        shape.draw_line(fitz.Point(x0, y), fitz.Point(x0 + pw, y))
        shape.finish(color=(0.88, 0.90, 0.94), width=0.6)
        page.insert_text((x0 - 28, y + 3), f"{tick:.2f}", fontsize=7.5, color=(0.35, 0.40, 0.48))

    group_w = pw / max(1, len(metrics))
    for m_idx, (m_key, m_label) in enumerate(metrics):
        gx = x0 + m_idx * group_w
        page.insert_text((gx + group_w / 2 - 14, y0 + ph + 14), m_label, fontsize=8.5, color=(0.15, 0.20, 0.30))
        slot = (group_w - 20) / max(1, len(configs))
        bar_w = min(22.0, max(8.0, slot - 4))
        for c_idx, cfg in enumerate(configs):
            cm = run.config_summaries[cfg].cutoff_metrics.get(cutoff_k)
            val = max(0.0, min(1.0, float(getattr(cm, m_key, 0.0)) if cm else 0.0))
            bh = val * ph
            bx = gx + 10 + c_idx * slot + (slot - bar_w) / 2
            by = y0 + ph - bh
            shape.draw_rect(fitz.Rect(bx, by, bx + bar_w, y0 + ph))
            shape.finish(color=CONFIG_COLORS[cfg], fill=CONFIG_COLORS[cfg])
            page.insert_text((bx, max(y0 + 8, by - 3)), f"{val:.2f}", fontsize=7, color=(0.2, 0.25, 0.33))
    shape.commit()


def _draw_latency_bars(
    page: fitz.Page,
    x0: float,
    y0: float,
    pw: float,
    ph: float,
    configs: list[str],
    run: BenchmarkRunRecord,
) -> None:
    shape = page.new_shape()
    max_lat = max(
        [1.0]
        + [
            getattr(run.config_summaries[c].latency, k)
            for c in configs
            for k, _, _ in LAT_COLORS
        ]
    ) * 1.18
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = y0 + ph * (1.0 - frac)
        shape.draw_line(fitz.Point(x0, y), fitz.Point(x0 + pw, y))
        shape.finish(color=(0.88, 0.90, 0.94), width=0.6)
        page.insert_text((x0 - 34, y + 3), f"{max_lat * frac:.1f}", fontsize=7.5, color=(0.35, 0.40, 0.48))

    group_w = pw / max(1, len(configs))
    for c_idx, cfg in enumerate(configs):
        gx = x0 + c_idx * group_w
        page.insert_text((gx + group_w / 2 - 22, y0 + ph + 14), CONFIG_SHORT[cfg], fontsize=8, color=(0.15, 0.20, 0.30))
        slot = (group_w - 18) / len(LAT_COLORS)
        bar_w = min(20.0, max(8.0, slot - 3))
        for s_idx, (s_key, _, s_col) in enumerate(LAT_COLORS):
            val = float(getattr(run.config_summaries[cfg].latency, s_key, 0.0))
            bh = (val / max_lat) * ph
            bx = gx + 9 + s_idx * slot + (slot - bar_w) / 2
            by = y0 + ph - bh
            shape.draw_rect(fitz.Rect(bx, by, bx + bar_w, y0 + ph))
            shape.finish(color=s_col, fill=s_col)
            page.insert_text((bx, max(y0 + 8, by - 3)), f"{val:.1f}", fontsize=7, color=(0.2, 0.25, 0.33))
    shape.commit()


def _draw_pr_curves(
    page: fitz.Page,
    x0: float,
    y0: float,
    pw: float,
    ph: float,
    configs: list[str],
    run: BenchmarkRunRecord,
) -> None:
    ks = [k for k in (1, 3, 5, 10) if k <= run.top_k] or [run.top_k]
    half_w = (pw - 28) / 2
    for panel_idx, (metric_key, label) in enumerate((("precision", "Precision@K"), ("recall", "Recall@K"))):
        px = x0 + panel_idx * (half_w + 28)
        page.insert_text((px + half_w / 2 - 24, y0 - 2), label, fontsize=8.5, color=(0.15, 0.20, 0.30))
        shape = page.new_shape()
        for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = y0 + ph * (1.0 - tick)
            shape.draw_line(fitz.Point(px, y), fitz.Point(px + half_w, y))
            shape.finish(color=(0.88, 0.90, 0.94), width=0.6)
            page.insert_text((px - 24, y + 3), f"{tick:.2f}", fontsize=7, color=(0.35, 0.40, 0.48))

        for k_idx, k_val in enumerate(ks):
            kx = px + (half_w / 2 if len(ks) == 1 else (k_idx / (len(ks) - 1)) * half_w)
            page.insert_text((kx - 8, y0 + ph + 13), f"K={k_val}", fontsize=7.5, color=(0.2, 0.25, 0.33))

        for cfg in configs:
            pts: list[fitz.Point] = []
            for k_idx, k_val in enumerate(ks):
                cm = run.config_summaries[cfg].cutoff_metrics.get(k_val)
                if not cm:
                    continue
                kx = px + (half_w / 2 if len(ks) == 1 else (k_idx / (len(ks) - 1)) * half_w)
                val = max(0.0, min(1.0, float(getattr(cm, metric_key, 0.0))))
                ky = y0 + ph * (1.0 - val)
                pts.append(fitz.Point(kx, ky))
            for i in range(len(pts) - 1):
                shape.draw_line(pts[i], pts[i + 1])
                shape.finish(color=CONFIG_COLORS[cfg], width=1.6)
            for p in pts:
                shape.draw_circle(p, 2.8)
                shape.finish(color=CONFIG_COLORS[cfg], fill=CONFIG_COLORS[cfg])
        shape.commit()


def _draw_category_bars(
    page: fitz.Page,
    x0: float,
    y0: float,
    pw: float,
    ph: float,
    configs: list[str],
    run: BenchmarkRunRecord,
    cutoff_k: int,
) -> None:
    cats = [
        c
        for c in CATEGORY_LABELS
        if any(cutoff_k in run.config_summaries[cfg].category_metrics.get(c, {}) for cfg in configs)
    ]
    if not cats:
        page.insert_text((x0 + 20, y0 + ph / 2), "No answerable category breakdown recorded.", fontsize=9, color=(0.4, 0.45, 0.5))
        return
    shape = page.new_shape()
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = y0 + ph * (1.0 - tick)
        shape.draw_line(fitz.Point(x0, y), fitz.Point(x0 + pw, y))
        shape.finish(color=(0.88, 0.90, 0.94), width=0.6)
        page.insert_text((x0 - 28, y + 3), f"{tick:.2f}", fontsize=7.5, color=(0.35, 0.40, 0.48))

    group_w = pw / len(cats)
    for idx, cat in enumerate(cats):
        gx = x0 + idx * group_w
        page.insert_text((gx + group_w / 2 - 22, y0 + ph + 14), CATEGORY_LABELS[cat], fontsize=8, color=(0.15, 0.20, 0.30))
        slot = (group_w - 16) / max(1, len(configs))
        bar_w = min(20.0, max(8.0, slot - 3))
        for c_idx, cfg in enumerate(configs):
            cm = run.config_summaries[cfg].category_metrics.get(cat, {}).get(cutoff_k)
            val = max(0.0, min(1.0, float(cm.ndcg) if cm else 0.0))
            bh = val * ph
            bx = gx + 8 + c_idx * slot + (slot - bar_w) / 2
            by = y0 + ph - bh
            shape.draw_rect(fitz.Rect(bx, by, bx + bar_w, y0 + ph))
            shape.finish(color=CONFIG_COLORS[cfg], fill=CONFIG_COLORS[cfg])
    shape.commit()


def _draw_relative_bars(
    page: fitz.Page,
    x0: float,
    y0: float,
    pw: float,
    ph: float,
    run: BenchmarkRunRecord,
    cutoff_k: int,
) -> None:
    items: list[tuple[str, float | None, float | None]] = []
    for cfg in ("C", "D"):
        deltas = run.baseline_deltas.get(cfg, [])
        for m in ("precision", "recall", "mrr", "ndcg"):
            kw = next((d for d in deltas if d.baseline_name == "keyword_baseline_A" and d.metric_name == m and d.cutoff_k == cutoff_k), None)
            sem = next((d for d in deltas if d.baseline_name == "semantic_baseline_B" and d.metric_name == m and d.cutoff_k == cutoff_k), None)
            if kw or sem:
                items.append((f"{cfg} {m.upper()}", kw.relative_pct_change if kw else None, sem.relative_pct_change if sem else None))

    if not items:
        page.insert_text((x0 + 20, y0 + ph / 2), "Requires both baseline (A/B) and hybrid (C/D) configs.", fontsize=9, color=(0.4, 0.45, 0.5))
        return

    max_abs = max([10.0] + [abs(v) for _, k_v, s_v in items for v in (k_v, s_v) if v is not None])
    bound = min(200.0, max_abs * 1.15)
    zero_y = y0 + ph / 2
    shape = page.new_shape()
    for tick in (-bound, -bound / 2, 0.0, bound / 2, bound):
        y = zero_y - (tick / bound) * (ph / 2)
        shape.draw_line(fitz.Point(x0, y), fitz.Point(x0 + pw, y))
        shape.finish(color=(0.25, 0.30, 0.40) if tick == 0 else (0.88, 0.90, 0.94), width=1.1 if tick == 0 else 0.6)
        page.insert_text((x0 - 34, y + 3), f"{tick:+.0f}%", fontsize=7.5, color=(0.35, 0.40, 0.48))

    group_w = pw / len(items)
    bar_w = min(14.0, max(6.0, (group_w - 10) / 2))
    for idx, (lbl, k_v, s_v) in enumerate(items):
        gx = x0 + idx * group_w
        page.insert_text((gx + 2, y0 + ph + 13), lbl, fontsize=7, color=(0.15, 0.20, 0.30))
        for val, col, ox in (
            (k_v, (0.39, 0.40, 0.95), gx + group_w / 2 - bar_w - 1),
            (s_v, (0.05, 0.65, 0.91), gx + group_w / 2 + 1),
        ):
            if val is None:
                continue
            clamped = max(-bound, min(bound, val))
            bh = max(1.5, abs(clamped / bound) * (ph / 2))
            by = zero_y - bh if clamped >= 0 else zero_y
            use_col = (0.94, 0.27, 0.27) if val < 0 else col
            shape.draw_rect(fitz.Rect(ox, by, ox + bar_w, by + bh))
            shape.finish(color=use_col, fill=use_col)
    shape.commit()


def _draw_historical_chart(
    page: fitz.Page,
    x0: float,
    y0: float,
    pw: float,
    ph: float,
    configs: list[str],
    compare: dict[str, Any] | None,
    cutoff_k: int,
) -> None:
    if not compare or not compare.get("runs"):
        page.insert_text((x0 + 20, y0 + ph / 2), "Select 2+ historical runs to render trend comparisons.", fontsize=9, color=(0.4, 0.45, 0.5))
        return
    runs_meta = compare["runs"]
    pts = compare.get("points", [])
    lat_max = max([1.0] + [float(p["mean_latency_ms"]) for p in pts]) * 1.15
    half_w = (pw - 28) / 2

    for panel_idx, (field_key, title, y_max) in enumerate(
        (("ndcg", f"nDCG@{cutoff_k}", 1.0), ("mean_latency_ms", "Mean Latency (ms)", lat_max))
    ):
        px = x0 + panel_idx * (half_w + 28)
        page.insert_text((px + half_w / 2 - 28, y0 - 2), title, fontsize=8.5, color=(0.15, 0.20, 0.30))
        shape = page.new_shape()
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = y0 + ph * (1.0 - frac)
            shape.draw_line(fitz.Point(px, y), fitz.Point(px + half_w, y))
            shape.finish(color=(0.88, 0.90, 0.94), width=0.6)
            page.insert_text((px - 28, y + 3), f"{y_max * frac:.2f}" if y_max == 1.0 else f"{y_max * frac:.0f}", fontsize=7, color=(0.35, 0.40, 0.48))

        for cfg in configs:
            line_pts: list[fitz.Point] = []
            for r_idx, r_meta in enumerate(runs_meta):
                match = next(
                    (p for p in pts if str(p["run_id"]) == str(r_meta["id"]) and p["config_code"] == cfg),
                    None,
                )
                if match is None:
                    continue
                rx = px + (half_w / 2 if len(runs_meta) == 1 else (r_idx / (len(runs_meta) - 1)) * half_w)
                val = float(match[field_key])
                ry = y0 + ph * (1.0 - min(1.0, val / y_max))
                line_pts.append(fitz.Point(rx, ry))
            for i in range(len(line_pts) - 1):
                shape.draw_line(line_pts[i], line_pts[i + 1])
                shape.finish(color=CONFIG_COLORS.get(cfg, (0.3, 0.3, 0.3)), width=1.6)
            for p in line_pts:
                shape.draw_circle(p, 2.8)
                shape.finish(color=CONFIG_COLORS.get(cfg, (0.3, 0.3, 0.3)), fill=CONFIG_COLORS.get(cfg, (0.3, 0.3, 0.3)))
        shape.commit()


def render_figure_png(
    run: BenchmarkRunRecord,
    figure_id: str,
    *,
    cutoff_k: int = 5,
    compare: dict[str, Any] | None = None,
    dpi: int = 300,
) -> bytes:
    """Render Figure 1..7 at high DPI (default 300 DPI) as PNG bytes from real benchmark results."""
    doc = fitz.open()
    try:
        page = doc.new_page(width=760, height=340)
        _draw_figure_on_rect(
            page,
            fitz.Rect(12, 12, 748, 328),
            run=run,
            figure_id=figure_id,
            cutoff_k=cutoff_k,
            compare=compare,
        )
        pix = page.get_pixmap(dpi=dpi)
        return pix.tobytes("png")
    finally:
        doc.close()


def generate_academic_markdown_report(
    run: BenchmarkRunRecord,
    *,
    cutoff_k: int = 5,
    compare: dict[str, Any] | None = None,
) -> str:
    """Generate the complete 13-section B.Tech academic Markdown evaluation report."""
    analysis = _analyze_outcomes(run, cutoff_k)
    configs = analysis["configs"]
    k_use = analysis["cutoff_k"]
    corpus = run.corpus_snapshot or {}
    doc_count = corpus.get("indexed_document_count", "N/A")
    chunk_count = corpus.get("indexed_chunk_count", "N/A")
    emb_count = corpus.get("embedded_chunk_count", "N/A")

    lines: list[str] = [
        "# Retrieval Evaluation & Benchmarking Technical Report",
        "",
        f"**Benchmark Run ID:** `{run.id}`  ",
        f"**Timestamp (UTC):** `{run.started_at.astimezone(timezone.utc).isoformat()}`  ",
        f"**Dataset:** `{run.dataset_name}` (v{run.dataset_version})  ",
        f"**Application Version:** `{run.app_version}`  ",
        "",
        "---",
        "",
        "## 1. Introduction",
        "This report documents a controlled experimental evaluation of the Enterprise Knowledge AI retrieval pipeline across isolated sparse, dense, hybrid fusion, and cross-encoder reranking stages.",
        "",
        "## 2. Objective",
        "Measure whether combining PostgreSQL Full-Text Search (`tsvector` / `ts_rank_cd`) with dense vector retrieval (`pgvector` HNSW cosine similarity) via Reciprocal Rank Fusion (RRF) and cross-encoder reranking improves ranking effectiveness over individual baselines, and quantify the associated retrieval latency trade-off.",
        "",
        "## 3. Dataset Description",
        f"- **Indexed Document Collection:** {doc_count} document(s), {chunk_count} chunk(s), {emb_count} dense embedding(s) (`collection_hash={corpus.get('collection_hash', 'N/A')}`).",
        f"- **Queries Evaluated:** {run.total_queries} human-verified query(ies) ({run.eligible_queries} eligible answerable queries with positive relevance labels; {run.unanswerable_queries} unanswerable query(ies) excluded from Recall/MRR/MAP/nDCG denominators).",
        "- **Graded Relevance Scale:** `0` (Not relevant), `1` (Partially relevant), `2` (Relevant), `3` (Highly relevant).",
        "",
        "## 4. Experimental Setup",
        f"- **Embedding Model:** `{run.embedding_model}` (`{run.embedding_dimension}` dimensions, normalized CPU inference).",
        f"- **Reranker Model:** `{run.reranker_model}`.",
        f"- **Database Indexes:** Keyword = `{run.database_index_info.get('keyword', 'PostgreSQL GIN tsvector + ts_rank_cd')}`; Semantic = `{run.database_index_info.get('semantic', 'pgvector HNSW cosine')}`.",
        f"- **Controlled Parameters:** `top_k={run.top_k}`, `candidate_k={run.candidate_k}`, `rrf_k={run.rrf_k}`, `repetitions={run.repetitions}`, `warmup_enabled={run.warmup_enabled}` (warm-up latencies stored separately: `{run.warmup_latencies_ms}`).",
        "- *Note:* No LLM generation is executed during retrieval benchmarking; retrieval wall-clock latency is measured independently with `time.perf_counter_ns()`.",
        "",
        "## 5. Search Configurations",
        "| ID | Configuration | Mechanism |",
        "|---|---|---|",
    ]
    for c in configs:
        spec = BENCHMARK_CONFIGURATIONS.get(c)
        lines.append(f"| {c} | {spec.name if spec else c} | {spec.description if spec else ''} |")

    lines.extend(
        [
            "",
            "## 6. Evaluation Metrics and Formulas",
            "- **Precision@K:** `P@K = |Retrieved[:K] ∩ Relevant| / K` (binary relevance `grade >= 1`).",
            "- **Recall@K:** `R@K = |Retrieved[:K] ∩ Relevant| / |Relevant|` (complete ground-truth set denominator).",
            "- **F1@K:** `2 * P@K * R@K / (P@K + R@K)` (zero-safe harmonic mean).",
            "- **MRR@K:** Mean across eligible queries of `1 / rank_first_relevant` within top `K`.",
            "- **MAP@K:** Mean across eligible queries of `AP@K = (1 / |Relevant|) * sum_{i=1..min(K, n)} (P@i * rel(i))` (full-recall `|Relevant|` denominator).",
            "- **nDCG@K:** Graded exponential gain `DCG@K = sum((2^rel_i - 1) / log2(i + 1))` normalized by `IDCG@K`.",
            "- **Latency:** Mean, Median, P95, Min, Max retrieval time (`ms`) across measured repetitions.",
            "",
            f"## 7. Comparative Metric Tables (Primary Cutoff K={k_use} & Multi-Cutoff Summary)",
            "| Config | K | Eligible n | P@K | R@K | F1@K | MRR@K | MAP@K | nDCG@K | Hit@K |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for c in configs:
        s = run.config_summaries[c]
        for k_val in sorted(s.cutoff_metrics.keys()):
            cm = s.cutoff_metrics[k_val]
            lines.append(
                f"| {c} | {k_val} | {cm.eligible_queries} | {cm.precision:.4f} | {cm.recall:.4f} | "
                f"{cm.f1:.4f} | {cm.mrr:.4f} | {cm.map:.4f} | {cm.ndcg:.4f} | {cm.hit_rate:.4f} |"
            )

    lines.extend(
        [
            "",
            "### Baseline Improvement & Regression Summary",
            "| Candidate | Baseline | Metric | Cutoff K | Baseline Val | Candidate Val | Delta (pp) | Relative Change (%) |",
            "|---|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for cand in ("B", "C", "D"):
        for d in run.baseline_deltas.get(cand, []):
            if d.cutoff_k == k_use and d.metric_name in ("precision", "recall", "f1", "mrr", "map", "ndcg"):
                lines.append(
                    f"| {cand} | {d.baseline_name} | {d.metric_name.upper()} | {d.cutoff_k} | "
                    f"{d.baseline_value:.4f} | {d.candidate_value:.4f} | {_fmt_pp(d.percentage_point_diff)} | {_fmt_pct(d.relative_pct_change)} |"
                )

    lines.extend(
        [
            "",
            "## 8. Graphical Figures",
            f"- **Figure 1:** Precision@{k_use}, Recall@{k_use}, and F1@{k_use} across Configurations.",
            f"- **Figure 2:** Ranking Quality Comparison (MRR@{k_use}, MAP@{k_use}, nDCG@{k_use}).",
            "- **Figure 3:** Retrieval Latency Comparison (Mean, Median, P95 ms).",
            "- **Figure 4:** Precision@K and Recall@K Curves (K = 1, 3, 5, 10).",
            f"- **Figure 5:** Query-Category Performance Comparison (nDCG@{k_use}).",
            f"- **Figure 6:** Relative Improvement (%) vs. Keyword (A) and Semantic (B) Baselines at K={k_use}.",
        ]
    )
    if compare:
        lines.append(f"- **Figure 7:** Historical Benchmark Comparison Across {len(compare.get('runs', []))} Runs.")

    lines.extend(
        [
            "",
            "## 9. Query-Level Observations",
            "| Query | Category | Config | MRR@K | nDCG@K | Latency (ms) | Status |",
            "|---|---|---|---:|---:|---:|---|",
        ]
    )
    for qr in run.query_results[:40]:
        cm = qr.metrics.cutoffs.get(k_use) if qr.metrics else None
        mrr_s = f"{cm.reciprocal_rank:.3f}" if cm and qr.metrics and qr.metrics.eligible_for_ranking_metrics else "N/A"
        ndcg_s = f"{cm.ndcg:.3f}" if cm and qr.metrics and qr.metrics.eligible_for_ranking_metrics else "N/A"
        lines.append(
            f"| {qr.query_code} | {qr.category} | {qr.config_code} | {mrr_s} | {ndcg_s} | {qr.latency_ms:.2f} | {qr.status} |"
        )

    lines.extend(
        [
            "",
            "## 10. Latency Analysis",
            "| Config | Samples | Mean (ms) | Median (ms) | P95 (ms) | Min (ms) | Max (ms) | Warm-up (ms) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for c in configs:
        l = run.config_summaries[c].latency
        w = run.warmup_latencies_ms.get(c)
        lines.append(
            f"| {c} | {l.sample_count} | {l.mean_ms:.2f} | {l.median_ms:.2f} | {l.p95_ms:.2f} | "
            f"{l.min_ms:.2f} | {l.max_ms:.2f} | {f'{w:.2f}' if w is not None else 'N/A'} |"
        )

    lines.extend(["", "## 11. Results and Discussion"])
    for m, (w_cfg, w_val) in analysis["winners"].items():
        lines.append(f"- Highest **{m.upper()}@{k_use}**: Config **{w_cfg}** ({w_val:.4f}).")
    for item in analysis["improvements"][:8]:
        lines.append(f"- *Gain observed:* {item}")
    if analysis["regressions"]:
        lines.append("- *Regressions observed (reported transparently):*")
        for item in analysis["regressions"][:8]:
            lines.append(f"  - {item}")
        lines.append(
            "  - *Discussion:* Hybrid fusion or reranking can trail single baselines when exact lexical terms match uniquely, semantic similarity is diluted by noisy keyword rank contributions in fixed-weight RRF, or cross-encoder scoring down-ranks domain jargon on small corpora."
        )
    else:
        lines.append("- No metric regressions were observed for Hybrid RRF / Reranking against baselines at this cutoff.")
    for ln in analysis["latency_notes"]:
        lines.append(f"- {ln}")

    if run.paired_confidence_intervals:
        lines.append("- **Paired Bootstrap 95% Confidence Intervals (2,000 resamples):**")
        for cfg, ci_list in run.paired_confidence_intervals.items():
            for ci in ci_list[:6]:
                lines.append(
                    f"  - `{ci.metric_name}`@{ci.cutoff_k} (n={ci.n_queries}): mean diff `{ci.mean_diff:+.4f}`, "
                    f"95% CI `[{ci.ci_lower:+.4f}, {ci.ci_upper:+.4f}]`, significant=`{ci.statistically_significant}`"
                )
    else:
        lines.append(
            f"- **Statistical Significance Note:** Eligible paired query count (`n={run.eligible_queries}`) is below the minimum threshold (`10`) for paired bootstrap confidence intervals; no statistical significance claim is made."
        )

    lines.extend(
        [
            "",
            "## 12. Limitations",
            f"- **Corpus & Sample Size:** Evaluated against {doc_count} indexed document(s) and {run.eligible_queries} eligible verified query(ies). Small query sets increase variance and limit generalizability.",
            "- **Sparse Baseline Implementation:** Configuration A uses PostgreSQL `tsvector` + `ts_rank_cd` cover density rather than Okapi BM25 length-normalized TF-IDF.",
            "- **Hardware Constraints:** Executed sequentially on CPU-only hardware; absolute latencies reflect host load and CPU cache state.",
            "",
            "## 13. Conclusion",
            f"Based strictly on this completed benchmark run (`{run.id}`) over `n={run.eligible_queries}` eligible queries at `K={k_use}`:",
        ]
    )
    if analysis["winners"].get("ndcg"):
        w_cfg, w_val = analysis["winners"]["ndcg"]
        lines.append(
            f"- Configuration **{w_cfg}** achieved the highest graded ranking quality (**nDCG@{k_use} = {w_val:.4f}**)."
        )
    if analysis["regressions"]:
        lines.append(
            f"- Because {len(analysis['regressions'])} regression(s) occurred versus single-stage baselines, hybrid pipelines should be tuned and weighed alongside their measured latency cost rather than assumed universally superior."
        )
    else:
        lines.append(
            "- Hybrid configurations matched or exceeded single-stage baselines on measured metrics in this run, subject to the corpus size and latency trade-offs above."
        )

    return "\n".join(lines)


def generate_academic_pdf_report(
    run: BenchmarkRunRecord,
    *,
    cutoff_k: int = 5,
    compare: dict[str, Any] | None = None,
) -> bytes:
    """Render a multi-page B.Tech academic PDF report containing text, metric tables, and vector Figures 1-7."""
    md_text = generate_academic_markdown_report(run, cutoff_k=cutoff_k, compare=compare)
    doc = fitz.open()
    try:
        # 1. Text & Tables pages cleanly paginated using monospace/proportional layout
        page = doc.new_page(width=612, height=792)  # US Letter portrait
        y = 48.0
        left = 44.0
        max_y = 748.0

        for raw_line in md_text.splitlines():
            line = raw_line.rstrip()
            if line.startswith("# "):
                fontsize = 15
                text = line[2:]
                color = (0.06, 0.12, 0.25)
                step = 20
            elif line.startswith("## "):
                fontsize = 11.5
                text = line[3:]
                color = (0.10, 0.24, 0.45)
                step = 16
            elif line.startswith("### "):
                fontsize = 10
                text = line[4:]
                color = (0.15, 0.28, 0.45)
                step = 14
            elif line.startswith("|"):
                fontsize = 7.2
                text = line
                color = (0.15, 0.18, 0.22)
                step = 11
            else:
                fontsize = 8.8
                text = line.replace("**", "").replace("`", "")
                color = (0.15, 0.18, 0.22)
                step = 12

            # Simple word wrap for prose lines
            chunks = [text] if (not text or text.startswith("|") or len(text) <= 95) else [
                text[i : i + 95] for i in range(0, len(text), 95)
            ]
            for chunk in chunks:
                if y + step > max_y:
                    page = doc.new_page(width=612, height=792)
                    y = 48.0
                if chunk:
                    page.insert_text(
                        (left, y),
                        chunk,
                        fontsize=fontsize,
                        fontname="cour" if text.startswith("|") else "helv",
                        color=color,
                    )
                y += step

        # 2. Dedicated Landscape / Full-Width Figure Pages (2 crisp vector figures per page)
        figure_ids = ["1", "2", "3", "4", "5", "6"]
        if compare and compare.get("runs"):
            figure_ids.append("7")

        for idx in range(0, len(figure_ids), 2):
            fig_page = doc.new_page(width=792, height=612)  # Landscape for high-legibility figures
            _draw_figure_on_rect(
                fig_page,
                fitz.Rect(24, 20, 768, 294),
                run=run,
                figure_id=figure_ids[idx],
                cutoff_k=cutoff_k,
                compare=compare,
            )
            if idx + 1 < len(figure_ids):
                _draw_figure_on_rect(
                    fig_page,
                    fitz.Rect(24, 310, 768, 586),
                    run=run,
                    figure_id=figure_ids[idx + 1],
                    cutoff_k=cutoff_k,
                    compare=compare,
                )

        return doc.tobytes()
    finally:
        doc.close()
