import { Download } from "lucide-react";
import { useRef, useState } from "react";
import type {
  ComparisonMethodKey,
  LiveComparisonDetail,
} from "../../types/api";
import { exportSvgToHighDpiPng } from "./RetrievalCharts";

export const COMPARISON_METHOD_META: Record<
  ComparisonMethodKey,
  { label: string; shortLabel: string; color: string; scoreBadge: string }
> = {
  keyword: {
    label: "Keyword Search (PostgreSQL FTS)",
    shortLabel: "Keyword FTS",
    color: "#64748b",
    scoreBadge: "FTS ts_rank_cd",
  },
  semantic: {
    label: "Semantic Search (pgvector)",
    shortLabel: "Semantic",
    color: "#0ea5e9",
    scoreBadge: "Cosine Similarity",
  },
  hybrid: {
    label: "Hybrid (RRF + Cross-Encoder)",
    shortLabel: "Hybrid (RRF + Rerank)",
    color: "#10b981",
    scoreBadge: "Cross-Encoder / RRF",
  },
};

const METHOD_KEYS: ComparisonMethodKey[] = ["keyword", "semantic", "hybrid"];

function ChartShell({
  title,
  subtitle,
  filename,
  svgRef,
  legend,
  children,
}: {
  title: string;
  subtitle: string;
  filename: string;
  svgRef: React.RefObject<SVGSVGElement | null>;
  legend?: { label: string; color: string }[];
  children: React.ReactNode;
}) {
  return (
    <figure className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold">{title}</h4>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{subtitle}</p>
        </div>
        <button
          type="button"
          onClick={() => exportSvgToHighDpiPng(svgRef.current, filename)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <Download className="h-3.5 w-3.5" />
          Export PNG
        </button>
      </div>
      {legend && legend.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-3 text-[11px]">
          {legend.map((item) => (
            <span key={item.label} className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
              <span className="inline-block h-2.5 w-3 rounded-sm" style={{ backgroundColor: item.color }} />
              {item.label}
            </span>
          ))}
        </div>
      )}
      {children}
    </figure>
  );
}

export function LiveMetricsGroupedChart({
  comparison,
  cutoffK,
}: {
  comparison: LiveComparisonDetail;
  cutoffK: 5 | 10;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [tooltip, setTooltip] = useState<string | null>(null);

  if (!comparison.evaluation.evaluation_sufficient) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-5 text-center text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
        <p className="font-semibold text-slate-700 dark:text-slate-200">
          Query Metrics Chart (Precision@{cutoffK}, Recall@{cutoffK}, F1@{cutoffK}, MRR@{cutoffK}, nDCG@{cutoffK})
        </p>
        <p className="mt-1">{comparison.evaluation.sufficiency_reason}</p>
      </div>
    );
  }

  const metricsSpec = [
    { key: "precision", label: `Precision@${cutoffK}` },
    { key: "recall", label: `Recall@${cutoffK}` },
    { key: "f1", label: `F1@${cutoffK}` },
    { key: "mrr", label: `MRR@${cutoffK}` },
    { key: "ndcg", label: `nDCG@${cutoffK}` },
  ] as const;

  const W = 760;
  const H = 290;
  const pad = { top: 20, right: 20, bottom: 48, left: 52 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;
  const groupW = plotW / metricsSpec.length;
  const barW = Math.min(28, (groupW - 22) / METHOD_KEYS.length);

  return (
    <ChartShell
      title={`Single-Query Evaluation Metrics Comparison (@${cutoffK})`}
      subtitle={`Computed from ${comparison.evaluation.positive_relevant_count} verified positive chunk(s) (${comparison.evaluation.labeled_chunks_count} labeled). Scale [0, 1].`}
      filename={`live-metrics-k${cutoffK}.png`}
      svgRef={svgRef}
      legend={METHOD_KEYS.map((k) => ({
        label: COMPARISON_METHOD_META[k].shortLabel,
        color: COMPARISON_METHOD_META[k].color,
      }))}
    >
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label="Live query metrics grouped bar chart">
        {[0, 0.25, 0.5, 0.75, 1].map((tick) => {
          const y = pad.top + plotH * (1 - tick);
          return (
            <g key={tick}>
              <line x1={pad.left} y1={y} x2={W - pad.right} y2={y} stroke="#e2e8f0" strokeDasharray="3 3" />
              <text x={pad.left - 8} y={y + 4} textAnchor="end" fontSize="11" fill="#64748b">
                {tick.toFixed(2)}
              </text>
            </g>
          );
        })}
        <line x1={pad.left} y1={pad.top + plotH} x2={W - pad.right} y2={pad.top + plotH} stroke="#94a3b8" />

        {metricsSpec.map((metric, mIdx) => {
          const groupStart = pad.left + mIdx * groupW + (groupW - METHOD_KEYS.length * (barW + 4)) / 2;
          return (
            <g key={metric.key}>
              {METHOD_KEYS.map((methodKey, bIdx) => {
                const panel = comparison.methods[methodKey];
                const bag = cutoffK === 10 && panel.metrics_at_10 ? panel.metrics_at_10 : panel.metrics_at_5;
                const val = bag ? Number(bag[metric.key] ?? 0) : 0;
                const bh = Math.max(0, Math.min(1, val)) * plotH;
                const x = groupStart + bIdx * (barW + 4);
                const y = pad.top + plotH - bh;
                return (
                  <g key={methodKey}>
                    <rect
                      x={x}
                      y={y}
                      width={barW}
                      height={bh}
                      rx={3}
                      fill={COMPARISON_METHOD_META[methodKey].color}
                      onMouseEnter={() =>
                        setTooltip(`${COMPARISON_METHOD_META[methodKey].shortLabel} — ${metric.label}: ${val.toFixed(3)}`)
                      }
                      onMouseLeave={() => setTooltip(null)}
                    >
                      <title>{`${COMPARISON_METHOD_META[methodKey].shortLabel} ${metric.label}: ${val.toFixed(3)}`}</title>
                    </rect>
                    <text x={x + barW / 2} y={Math.max(pad.top + 10, y - 4)} textAnchor="middle" fontSize="9.5" fill="#475569">
                      {val.toFixed(2)}
                    </text>
                  </g>
                );
              })}
              <text
                x={pad.left + mIdx * groupW + groupW / 2}
                y={H - 14}
                textAnchor="middle"
                fontSize="11"
                fontWeight="600"
                fill="#475569"
              >
                {metric.label}
              </text>
            </g>
          );
        })}
      </svg>
      {tooltip && <div className="mt-1 text-xs font-medium text-brand-600 dark:text-brand-400">{tooltip}</div>}
    </ChartShell>
  );
}

export function LiveLatencyComparisonChart({ comparison }: { comparison: LiveComparisonDetail }) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const latencies = METHOD_KEYS.map((k) => ({
    key: k,
    label: COMPARISON_METHOD_META[k].shortLabel,
    color: COMPARISON_METHOD_META[k].color,
    ms: comparison.methods[k].latency_ms,
    retrievalMs: comparison.methods[k].retrieval_ms,
    rerankMs: comparison.methods[k].rerank_ms,
  }));
  const maxMs = Math.max(10, ...latencies.map((l) => l.ms));
  const W = 760;
  const H = 220;
  const pad = { top: 20, right: 88, bottom: 30, left: 168 };
  const plotW = W - pad.left - pad.right;
  const rowH = (H - pad.top - pad.bottom) / latencies.length;

  return (
    <ChartShell
      title="Retrieval Latency Comparison (ms)"
      subtitle="Measured independently of LLM generation via monotonic high-resolution timer."
      filename="live-latency-comparison.png"
      svgRef={svgRef}
    >
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label="Retrieval latency comparison bar chart">
        {latencies.map((item, idx) => {
          const y = pad.top + idx * rowH + 10;
          const bh = Math.min(28, rowH - 18);
          const bw = Math.max(4, (item.ms / maxMs) * plotW);
          return (
            <g key={item.key}>
              <text x={pad.left - 10} y={y + bh / 2 + 4} textAnchor="end" fontSize="11.5" fontWeight="600" fill="#475569">
                {item.label}
              </text>
              <rect x={pad.left} y={y} width={plotW} height={bh} rx={4} fill="#f1f5f9" />
              <rect x={pad.left} y={y} width={bw} height={bh} rx={4} fill={item.color}>
                <title>
                  {item.key === "hybrid" && item.rerankMs > 0
                    ? `${item.label}: ${item.ms.toFixed(1)} ms (retrieval ${item.retrievalMs.toFixed(0)} ms + rerank ${item.rerankMs.toFixed(0)} ms)`
                    : `${item.label}: ${item.ms.toFixed(1)} ms`}
                </title>
              </rect>
              <text x={pad.left + bw + 8} y={y + bh / 2 + 4} fontSize="11" fontWeight="600" fill="#334155">
                {item.ms.toFixed(1)} ms
              </text>
            </g>
          );
        })}
        <text x={pad.left + plotW / 2} y={H - 8} textAnchor="middle" fontSize="11" fill="#64748b">
          Elapsed Retrieval Latency (milliseconds)
        </text>
      </svg>
    </ChartShell>
  );
}

export function RelevantChunkRankChart({ comparison }: { comparison: LiveComparisonDetail }) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const points = comparison.relevant_rank_positions;

  if (!points || points.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-5 text-center text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
        <p className="font-semibold text-slate-700 dark:text-slate-200">
          Ranking Position Chart (Relevant Chunks #1–#{comparison.top_k})
        </p>
        <p className="mt-1">
          Grade at least one retrieved chunk as partially relevant (1), relevant (2), or highly relevant (3) to visualize rank placement across Keyword, Semantic, and Hybrid.
        </p>
      </div>
    );
  }

  const maxRank = comparison.top_k;
  const W = 760;
  const H = 90 + points.length * 46;
  const pad = { top: 28, right: 64, bottom: 24, left: 220 };
  const plotW = W - pad.left - pad.right;
  const cols = maxRank + 1; // 1..top_k plus "Miss" column at far right
  const stepX = plotW / (cols - 1);

  const rankToX = (rank: number | null): number =>
    rank !== null && rank >= 1 && rank <= maxRank
      ? pad.left + (rank - 1) * stepX
      : pad.left + maxRank * stepX;

  return (
    <ChartShell
      title={`Relevant Chunk Ranking Positions (#1 Best → #${maxRank} / Not in Top-${maxRank})`}
      subtitle="Shows where each verified relevant chunk (grade 1–3) ranks under Keyword vs Semantic vs Hybrid."
      filename="live-ranking-positions.png"
      svgRef={svgRef}
      legend={METHOD_KEYS.map((k) => ({
        label: COMPARISON_METHOD_META[k].shortLabel,
        color: COMPARISON_METHOD_META[k].color,
      }))}
    >
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label="Relevant chunk ranking comparison chart">
        {Array.from({ length: maxRank }, (_, i) => i + 1).map((r) => {
          const x = rankToX(r);
          return (
            <g key={r}>
              <line x1={x} y1={pad.top} x2={x} y2={H - pad.bottom} stroke="#e2e8f0" strokeDasharray="3 3" />
              <text x={x} y={16} textAnchor="middle" fontSize="10.5" fontWeight="600" fill="#64748b">
                #{r}
              </text>
            </g>
          );
        })}
        <g>
          <line x1={rankToX(null)} y1={pad.top} x2={rankToX(null)} y2={H - pad.bottom} stroke="#fca5a5" strokeDasharray="4 3" />
          <text x={rankToX(null)} y={16} textAnchor="middle" fontSize="10" fontWeight="600" fill="#dc2626">
            Miss
          </text>
        </g>

        {points.map((pt, idx) => {
          const y = pad.top + 18 + idx * 46;
          const shortName = pt.file_name.length > 22 ? `${pt.file_name.slice(0, 20)}…` : pt.file_name;
          const ranks: { key: ComparisonMethodKey; r: number | null; dy: number }[] = [
            { key: "keyword", r: pt.keyword_rank, dy: -8 },
            { key: "semantic", r: pt.semantic_rank, dy: 0 },
            { key: "hybrid", r: pt.hybrid_rank, dy: 8 },
          ];
          return (
            <g key={pt.chunk_id}>
              <line x1={pad.left} y1={y} x2={rankToX(null)} y2={y} stroke="#f1f5f9" />
              <text x={pad.left - 10} y={y - 2} textAnchor="end" fontSize="11" fontWeight="600" fill="#334155">
                {shortName} (c{pt.chunk_index})
              </text>
              <text x={pad.left - 10} y={y + 12} textAnchor="end" fontSize="9.5" fill="#10b981">
                Grade {pt.relevance_grade} · {pt.relevance_label}
              </text>
              {ranks.map((item) => {
                const cx = rankToX(item.r);
                const cy = y + item.dy;
                return (
                  <g key={item.key}>
                    <circle
                      cx={cx}
                      cy={cy}
                      r={6}
                      fill={item.r === null ? "#ffffff" : COMPARISON_METHOD_META[item.key].color}
                      stroke={COMPARISON_METHOD_META[item.key].color}
                      strokeWidth={2}
                    >
                      <title>
                        {`${COMPARISON_METHOD_META[item.key].shortLabel}: ${
                          item.r !== null ? `Rank #${item.r}` : `Not in Top-${maxRank}`
                        }`}
                      </title>
                    </circle>
                    <text x={cx + 9} y={cy + 3} fontSize="9" fill="#475569">
                      {item.r !== null ? `#${item.r}` : "—"}
                    </text>
                  </g>
                );
              })}
            </g>
          );
        })}
      </svg>
    </ChartShell>
  );
}
