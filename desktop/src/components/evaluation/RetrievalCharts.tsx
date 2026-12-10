import { Download } from "lucide-react";
import { useRef, useState } from "react";
import type {
  BenchmarkCompareResponse,
  BenchmarkConfigCode,
  BenchmarkRunDetail,
  CutoffAggregateMetrics,
} from "../../types/api";

const CONFIG_ORDER: BenchmarkConfigCode[] = ["A", "B", "C", "D"];

export const CONFIG_META: Record<
  BenchmarkConfigCode,
  { shortLabel: string; fullLabel: string; color: string }
> = {
  A: {
    shortLabel: "A: FTS Keyword",
    fullLabel: "Config A — Keyword Search (PostgreSQL FTS)",
    color: "#64748b",
  },
  B: {
    shortLabel: "B: Semantic",
    fullLabel: "Config B — Semantic Search (pgvector Cosine)",
    color: "#0ea5e9",
  },
  C: {
    shortLabel: "C: Hybrid RRF",
    fullLabel: "Config C — Hybrid Search (FTS + Semantic + RRF)",
    color: "#f59e0b",
  },
  D: {
    shortLabel: "D: Hybrid+Rerank",
    fullLabel: "Config D — Hybrid RRF + Cross-Encoder Reranking",
    color: "#10b981",
  },
};

const CATEGORY_LABELS: Record<string, string> = {
  exact_keyword: "Exact Keyword",
  semantic_paraphrased: "Semantic",
  technical: "Technical",
  multi_concept: "Multi-Concept",
};

export function exportSvgToHighDpiPng(svgEl: SVGSVGElement | null, filename: string): void {
  if (!svgEl) return;
  const clone = svgEl.cloneNode(true) as SVGSVGElement;
  const vb = svgEl.viewBox.baseVal;
  const width = vb && vb.width > 0 ? vb.width : 760;
  const height = vb && vb.height > 0 ? vb.height : 320;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("width", String(width));
  clone.setAttribute("height", String(height));

  const xml = new XMLSerializer().serializeToString(clone);
  const svgBlob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(svgBlob);
  const img = new Image();
  img.onload = () => {
    const scale = 3; // 3x high-resolution suitable for PowerPoint and academic reports
    const canvas = document.createElement("canvas");
    canvas.width = width * scale;
    canvas.height = height * scale;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.scale(scale, scale);
      ctx.drawImage(img, 0, 0, width, height);
      canvas.toBlob((pngBlob) => {
        if (!pngBlob) return;
        const dlUrl = URL.createObjectURL(pngBlob);
        const link = document.createElement("a");
        link.href = dlUrl;
        link.download = filename;
        link.click();
        URL.revokeObjectURL(dlUrl);
      }, "image/png");
    }
    URL.revokeObjectURL(url);
  };
  img.src = url;
}

interface ChartFrameProps {
  figureNumber: string;
  title: string;
  caption: string;
  queryCountLabel: string;
  filename: string;
  svgRef: React.RefObject<SVGSVGElement | null>;
  legendItems?: { label: string; color: string; dashed?: boolean }[];
  children: React.ReactNode;
}

function FigureCard({
  figureNumber,
  title,
  caption,
  queryCountLabel,
  filename,
  svgRef,
  legendItems,
  children,
}: ChartFrameProps) {
  return (
    <figure className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-brand-600/10 px-2 py-0.5 text-[11px] font-bold text-brand-700 dark:text-brand-300">
              {figureNumber}
            </span>
            <h4 className="text-sm font-semibold">{title}</h4>
          </div>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{queryCountLabel}</p>
        </div>
        <button
          type="button"
          onClick={() => exportSvgToHighDpiPng(svgRef.current, filename)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <Download className="h-3.5 w-3.5" />
          Export PNG
        </button>
      </div>

      {legendItems && legendItems.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-3 text-[11px]">
          {legendItems.map((item) => (
            <span key={item.label} className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
              <span
                className="inline-block h-2.5 w-3 rounded-sm"
                style={{
                  backgroundColor: item.dashed ? "transparent" : item.color,
                  borderTop: item.dashed ? `2px dashed ${item.color}` : undefined,
                }}
              />
              {item.label}
            </span>
          ))}
        </div>
      )}

      <div className="w-full overflow-x-auto">{children}</div>

      <figcaption className="mt-2 border-t border-slate-100 pt-2 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
        <strong>{figureNumber}:</strong> {caption}
      </figcaption>
    </figure>
  );
}

interface TooltipState {
  x: number;
  y: number;
  lines: string[];
}

function SvgTooltip({ tooltip }: { tooltip: TooltipState | null }) {
  if (!tooltip) return null;
  const boxWidth = 220;
  const boxHeight = 16 + tooltip.lines.length * 14;
  const tx = Math.min(Math.max(8, tooltip.x - boxWidth / 2), 760 - boxWidth - 8);
  const ty = Math.max(8, tooltip.y - boxHeight - 8);
  return (
    <g pointerEvents="none">
      <rect
        x={tx}
        y={ty}
        width={boxWidth}
        height={boxHeight}
        rx={6}
        fill="#0f172a"
        fillOpacity={0.94}
        stroke="#334155"
      />
      {tooltip.lines.map((line, i) => (
        <text
          key={`${line}-${i}`}
          x={tx + 8}
          y={ty + 17 + i * 14}
          fontSize={10.5}
          fill="#f8fafc"
          fontFamily="ui-sans-serif, system-ui, sans-serif"
        >
          {line}
        </text>
      ))}
    </g>
  );
}

function resolveCutoffSummary(
  run: BenchmarkRunDetail,
  cfg: BenchmarkConfigCode,
  cutoffK: number,
  categoryFilter: string
): CutoffAggregateMetrics | null {
  const s = run.config_summaries[cfg];
  if (!s) return null;
  if (categoryFilter === "__all__") {
    return s.cutoff_metrics[String(cutoffK)] ?? null;
  }
  const catMap = s.category_metrics[categoryFilter];
  return catMap?.[String(cutoffK)] ?? null;
}

interface GroupedMetricChartProps {
  figureNumber: string;
  title: string;
  caption: string;
  filename: string;
  run: BenchmarkRunDetail;
  cutoffK: number;
  categoryFilter: string;
  metrics: { key: keyof CutoffAggregateMetrics; label: string }[];
}

export function NormalizedGroupedBarFigure({
  figureNumber,
  title,
  caption,
  filename,
  run,
  cutoffK,
  categoryFilter,
  metrics,
}: GroupedMetricChartProps) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);

  const configs = CONFIG_ORDER.filter((c) => Boolean(run.config_summaries[c]));
  const eligibleCount =
    configs.reduce((acc, c) => {
      const m = resolveCutoffSummary(run, c, cutoffK, categoryFilter);
      return m ? Math.max(acc, m.eligible_queries) : acc;
    }, 0) || 0;

  const width = 760;
  const height = 300;
  const margin = { top: 24, right: 20, bottom: 52, left: 56 };
  const plotW = width - margin.left - margin.right;
  const plotH = height - margin.top - margin.bottom;
  const groupW = plotW / Math.max(1, metrics.length);

  return (
    <FigureCard
      figureNumber={figureNumber}
      title={title}
      caption={caption}
      queryCountLabel={`Evaluated eligible queries: n = ${eligibleCount} | Cutoff K = ${cutoffK} | Category: ${categoryFilter === "__all__" ? "All Eligible" : CATEGORY_LABELS[categoryFilter] || categoryFilter}`}
      filename={filename}
      svgRef={svgRef}
      legendItems={configs.map((c) => ({ label: CONFIG_META[c].shortLabel, color: CONFIG_META[c].color }))}
    >
      <svg
        ref={svgRef}
        viewBox={`0 0 ${width} ${height}`}
        className="h-auto w-full max-w-[760px]"
        role="img"
        aria-label={title}
      >
        <rect x={0} y={0} width={width} height={height} fill="#ffffff" rx={8} />
        {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
          const y = margin.top + plotH * (1 - tick);
          return (
            <g key={tick}>
              <line x1={margin.left} y1={y} x2={width - margin.right} y2={y} stroke="#e2e8f0" />
              <text x={margin.left - 8} y={y + 4} textAnchor="end" fontSize={10.5} fill="#475569">
                {tick.toFixed(2)}
              </text>
            </g>
          );
        })}
        <text
          x={16}
          y={margin.top + plotH / 2}
          transform={`rotate(-90 16 ${margin.top + plotH / 2})`}
          textAnchor="middle"
          fontSize={11}
          fill="#334155"
        >
          Score (0.0 – 1.0)
        </text>

        {metrics.map((metric, mIdx) => {
          const gx = margin.left + mIdx * groupW;
          const innerPad = 24;
          const barSlot = (groupW - innerPad * 2) / Math.max(1, configs.length);
          const barW = Math.min(34, barSlot - 6);
          return (
            <g key={String(metric.key)}>
              <text
                x={gx + groupW / 2}
                y={height - 20}
                textAnchor="middle"
                fontSize={11.5}
                fontWeight={600}
                fill="#1e293b"
              >
                {metric.label}@{cutoffK}
              </text>
              {configs.map((cfg, cIdx) => {
                const cm = resolveCutoffSummary(run, cfg, cutoffK, categoryFilter);
                const val = cm ? Number(cm[metric.key] ?? 0) : 0;
                const bh = Math.max(0, Math.min(1, val)) * plotH;
                const bx = gx + innerPad + cIdx * barSlot + (barSlot - barW) / 2;
                const by = margin.top + plotH - bh;
                return (
                  <g key={cfg}>
                    <rect
                      x={bx}
                      y={by}
                      width={barW}
                      height={bh}
                      rx={3}
                      fill={CONFIG_META[cfg].color}
                      onMouseEnter={() =>
                        setTooltip({
                          x: bx + barW / 2,
                          y: by,
                          lines: [
                            CONFIG_META[cfg].shortLabel,
                            `${metric.label}@${cutoffK}: ${val.toFixed(4)}`,
                            `Eligible queries: n=${cm?.eligible_queries ?? 0}`,
                          ],
                        })
                      }
                      onMouseLeave={() => setTooltip(null)}
                    />
                    <text x={bx + barW / 2} y={Math.max(margin.top + 10, by - 4)} textAnchor="middle" fontSize={9.5} fill="#334155">
                      {val.toFixed(2)}
                    </text>
                  </g>
                );
              })}
            </g>
          );
        })}
        <SvgTooltip tooltip={tooltip} />
      </svg>
    </FigureCard>
  );
}

export function LatencyComparisonFigure({ run }: { run: BenchmarkRunDetail }) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);
  const configs = CONFIG_ORDER.filter((c) => Boolean(run.config_summaries[c]));

  const statSeries = [
    { key: "mean_ms" as const, label: "Mean", color: "#3b82f6" },
    { key: "median_ms" as const, label: "Median", color: "#14b8a6" },
    { key: "p95_ms" as const, label: "P95", color: "#f97316" },
  ];

  const maxLat = Math.max(
    1,
    ...configs.flatMap((c) => {
      const l = run.config_summaries[c]?.latency;
      return l ? [l.mean_ms, l.median_ms, l.p95_ms] : [0];
    })
  );
  const yMax = maxLat * 1.18;

  const width = 760;
  const height = 300;
  const margin = { top: 24, right: 20, bottom: 52, left: 64 };
  const plotW = width - margin.left - margin.right;
  const plotH = height - margin.top - margin.bottom;
  const groupW = plotW / Math.max(1, configs.length);

  return (
    <FigureCard
      figureNumber="Figure 3"
      title="Retrieval Latency Comparison (Mean, Median, P95)"
      caption="Measured retrieval-only wall-clock latency in milliseconds across sequential repetitions (warm-up and LLM generation excluded)."
      queryCountLabel={`Queries: ${run.total_queries} | Repetitions: ${run.repetitions} | Samples/config: ${run.config_summaries[configs[0]]?.latency.sample_count ?? 0}`}
      filename={`figure-3-latency-${run.id.slice(0, 8)}.png`}
      svgRef={svgRef}
      legendItems={statSeries.map((s) => ({ label: `${s.label} (ms)`, color: s.color }))}
    >
      <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className="h-auto w-full max-w-[760px]" role="img" aria-label="Retrieval Latency Chart">
        <rect x={0} y={0} width={width} height={height} fill="#ffffff" rx={8} />
        {[0, 0.25, 0.5, 0.75, 1.0].map((frac) => {
          const val = yMax * frac;
          const y = margin.top + plotH * (1 - frac);
          return (
            <g key={frac}>
              <line x1={margin.left} y1={y} x2={width - margin.right} y2={y} stroke="#e2e8f0" />
              <text x={margin.left - 8} y={y + 4} textAnchor="end" fontSize={10.5} fill="#475569">
                {val.toFixed(1)}
              </text>
            </g>
          );
        })}
        <text
          x={18}
          y={margin.top + plotH / 2}
          transform={`rotate(-90 18 ${margin.top + plotH / 2})`}
          textAnchor="middle"
          fontSize={11}
          fill="#334155"
        >
          Latency (ms)
        </text>

        {configs.map((cfg, cIdx) => {
          const l = run.config_summaries[cfg].latency;
          const gx = margin.left + cIdx * groupW;
          const pad = 20;
          const barSlot = (groupW - pad * 2) / statSeries.length;
          const barW = Math.min(30, barSlot - 5);
          return (
            <g key={cfg}>
              <text x={gx + groupW / 2} y={height - 20} textAnchor="middle" fontSize={11} fontWeight={600} fill="#1e293b">
                {CONFIG_META[cfg].shortLabel}
              </text>
              {statSeries.map((st, sIdx) => {
                const v = l[st.key];
                const bh = (v / yMax) * plotH;
                const bx = gx + pad + sIdx * barSlot + (barSlot - barW) / 2;
                const by = margin.top + plotH - bh;
                return (
                  <g key={st.key}>
                    <rect
                      x={bx}
                      y={by}
                      width={barW}
                      height={bh}
                      rx={3}
                      fill={st.color}
                      onMouseEnter={() =>
                        setTooltip({
                          x: bx + barW / 2,
                          y: by,
                          lines: [
                            CONFIG_META[cfg].shortLabel,
                            `${st.label}: ${v.toFixed(2)} ms`,
                            `Min/Max: ${l.min_ms.toFixed(1)} / ${l.max_ms.toFixed(1)} ms`,
                          ],
                        })
                      }
                      onMouseLeave={() => setTooltip(null)}
                    />
                    <text x={bx + barW / 2} y={Math.max(margin.top + 10, by - 4)} textAnchor="middle" fontSize={9.5} fill="#334155">
                      {v.toFixed(1)}
                    </text>
                  </g>
                );
              })}
            </g>
          );
        })}
        <SvgTooltip tooltip={tooltip} />
      </svg>
    </FigureCard>
  );
}

export function PrecisionRecallCurvesFigure({
  run,
  categoryFilter,
}: {
  run: BenchmarkRunDetail;
  categoryFilter: string;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);
  const configs = CONFIG_ORDER.filter((c) => Boolean(run.config_summaries[c]));
  const ks = [1, 3, 5, 10].filter((k) => k <= run.top_k);
  const eligible =
    configs.reduce((acc, c) => {
      const m = resolveCutoffSummary(run, c, ks[0] || 5, categoryFilter);
      return m ? Math.max(acc, m.eligible_queries) : acc;
    }, 0) || 0;

  const width = 760;
  const height = 310;
  const renderPanel = (
    metricKey: "precision" | "recall",
    panelTitle: string,
    offsetX: number,
    panelW: number
  ) => {
    const padL = 44;
    const padR = 16;
    const padT = 32;
    const padB = 46;
    const pw = panelW - padL - padR;
    const ph = height - padT - padB;
    return (
      <g key={metricKey} transform={`translate(${offsetX}, 0)`}>
        <text x={padL + pw / 2} y={18} textAnchor="middle" fontSize={12} fontWeight={700} fill="#1e293b">
          {panelTitle}
        </text>
        {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
          const y = padT + ph * (1 - tick);
          return (
            <g key={tick}>
              <line x1={padL} y1={y} x2={panelW - padR} y2={y} stroke="#e2e8f0" />
              <text x={padL - 6} y={y + 3.5} textAnchor="end" fontSize={9.5} fill="#475569">
                {tick.toFixed(2)}
              </text>
            </g>
          );
        })}
        {ks.map((kVal, kIdx) => {
          const x = ks.length <= 1 ? padL + pw / 2 : padL + (kIdx / (ks.length - 1)) * pw;
          return (
            <g key={kVal}>
              <line x1={x} y1={padT} x2={x} y2={padT + ph} stroke="#f1f5f9" />
              <text x={x} y={height - 20} textAnchor="middle" fontSize={10.5} fill="#334155">
                K={kVal}
              </text>
            </g>
          );
        })}
        {configs.map((cfg) => {
          const pts = ks
            .map((kVal, kIdx) => {
              const m = resolveCutoffSummary(run, cfg, kVal, categoryFilter);
              if (!m) return null;
              const x = ks.length <= 1 ? padL + pw / 2 : padL + (kIdx / (ks.length - 1)) * pw;
              const v = Number(m[metricKey]);
              const y = padT + ph * (1 - Math.max(0, Math.min(1, v)));
              return { x, y, kVal, v };
            })
            .filter((p): p is { x: number; y: number; kVal: number; v: number } => p !== null);

          if (pts.length === 0) return null;
          const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x},${p.y}`).join(" ");
          return (
            <g key={cfg}>
              <path d={d} fill="none" stroke={CONFIG_META[cfg].color} strokeWidth={2.2} />
              {pts.map((p) => (
                <circle
                  key={`${cfg}-${p.kVal}`}
                  cx={p.x}
                  cy={p.y}
                  r={4.2}
                  fill={CONFIG_META[cfg].color}
                  stroke="#ffffff"
                  strokeWidth={1.2}
                  onMouseEnter={() =>
                    setTooltip({
                      x: offsetX + p.x,
                      y: p.y,
                      lines: [
                        CONFIG_META[cfg].shortLabel,
                        `${metricKey === "precision" ? "Precision" : "Recall"}@${p.kVal}: ${p.v.toFixed(4)}`,
                        `Eligible queries: n=${eligible}`,
                      ],
                    })
                  }
                  onMouseLeave={() => setTooltip(null)}
                />
              ))}
            </g>
          );
        })}
      </g>
    );
  };

  return (
    <FigureCard
      figureNumber="Figure 4"
      title="Precision@K and Recall@K Curves (K = 1, 3, 5, 10)"
      caption="Measured effectiveness directly evaluated at integer cutoffs K = 1, 3, 5, and 10 (uninterpolated observed points)."
      queryCountLabel={`Evaluated eligible queries: n = ${eligible} | Cutoffs: ${ks.join(", ")}`}
      filename={`figure-4-pr-curves-${run.id.slice(0, 8)}.png`}
      svgRef={svgRef}
      legendItems={configs.map((c) => ({ label: CONFIG_META[c].shortLabel, color: CONFIG_META[c].color }))}
    >
      <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className="h-auto w-full max-w-[760px]" role="img" aria-label="Precision and Recall Curves">
        <rect x={0} y={0} width={width} height={height} fill="#ffffff" rx={8} />
        {renderPanel("precision", "Precision@K (0.0 – 1.0)", 0, 380)}
        {renderPanel("recall", "Recall@K (0.0 – 1.0)", 380, 380)}
        <SvgTooltip tooltip={tooltip} />
      </svg>
    </FigureCard>
  );
}

export function CategoryPerformanceFigure({
  run,
  cutoffK,
  metricKey,
}: {
  run: BenchmarkRunDetail;
  cutoffK: number;
  metricKey: "precision" | "recall" | "f1" | "mrr" | "ndcg";
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);
  const configs = CONFIG_ORDER.filter((c) => Boolean(run.config_summaries[c]));

  const cats = Object.keys(CATEGORY_LABELS).filter((cat) =>
    configs.some((c) => Boolean(run.config_summaries[c]?.category_metrics[cat]?.[String(cutoffK)]))
  );

  const width = 760;
  const height = 300;
  const margin = { top: 24, right: 20, bottom: 56, left: 56 };
  const plotW = width - margin.left - margin.right;
  const plotH = height - margin.top - margin.bottom;
  const groupW = plotW / Math.max(1, cats.length);

  return (
    <FigureCard
      figureNumber="Figure 5"
      title={`Query Category Comparison (${metricKey.toUpperCase()}@${cutoffK})`}
      caption="Breakdown of retrieval quality across answerable query categories (exact keyword, semantic, technical, and multi-concept; unanswerable queries tracked separately)."
      queryCountLabel={`Cutoff K = ${cutoffK} | Active categories: ${cats.length}`}
      filename={`figure-5-categories-${metricKey}-k${cutoffK}.png`}
      svgRef={svgRef}
      legendItems={configs.map((c) => ({ label: CONFIG_META[c].shortLabel, color: CONFIG_META[c].color }))}
    >
      {cats.length === 0 ? (
        <p className="py-8 text-center text-xs text-slate-500">
          No eligible non-unanswerable categories present in this benchmark run.
        </p>
      ) : (
        <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className="h-auto w-full max-w-[760px]" role="img" aria-label="Query Category Comparison">
          <rect x={0} y={0} width={width} height={height} fill="#ffffff" rx={8} />
          {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
            const y = margin.top + plotH * (1 - tick);
            return (
              <g key={tick}>
                <line x1={margin.left} y1={y} x2={width - margin.right} y2={y} stroke="#e2e8f0" />
                <text x={margin.left - 8} y={y + 4} textAnchor="end" fontSize={10.5} fill="#475569">
                  {tick.toFixed(2)}
                </text>
              </g>
            );
          })}
          {cats.map((cat, idx) => {
            const gx = margin.left + idx * groupW;
            const nCat = configs.reduce(
              (acc, c) =>
                Math.max(acc, run.config_summaries[c]?.category_metrics[cat]?.[String(cutoffK)]?.eligible_queries ?? 0),
              0
            );
            const pad = 18;
            const slot = (groupW - pad * 2) / Math.max(1, configs.length);
            const barW = Math.min(28, slot - 4);
            return (
              <g key={cat}>
                <text x={gx + groupW / 2} y={height - 26} textAnchor="middle" fontSize={11} fontWeight={600} fill="#1e293b">
                  {CATEGORY_LABELS[cat] || cat}
                </text>
                <text x={gx + groupW / 2} y={height - 12} textAnchor="middle" fontSize={10} fill="#64748b">
                  (n={nCat})
                </text>
                {configs.map((cfg, cIdx) => {
                  const cm = run.config_summaries[cfg]?.category_metrics[cat]?.[String(cutoffK)];
                  const val = cm ? Number(cm[metricKey]) : 0;
                  const bh = Math.max(0, Math.min(1, val)) * plotH;
                  const bx = gx + pad + cIdx * slot + (slot - barW) / 2;
                  const by = margin.top + plotH - bh;
                  return (
                    <rect
                      key={cfg}
                      x={bx}
                      y={by}
                      width={barW}
                      height={bh}
                      rx={3}
                      fill={CONFIG_META[cfg].color}
                      onMouseEnter={() =>
                        setTooltip({
                          x: bx + barW / 2,
                          y: by,
                          lines: [
                            `${CATEGORY_LABELS[cat]} (n=${nCat})`,
                            CONFIG_META[cfg].shortLabel,
                            `${metricKey.toUpperCase()}@${cutoffK}: ${val.toFixed(4)}`,
                          ],
                        })
                      }
                      onMouseLeave={() => setTooltip(null)}
                    />
                  );
                })}
              </g>
            );
          })}
          <SvgTooltip tooltip={tooltip} />
        </svg>
      )}
    </FigureCard>
  );
}

export function RelativeImprovementFigure({
  run,
  cutoffK,
}: {
  run: BenchmarkRunDetail;
  cutoffK: number;
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);

  const metricsToPlot = ["precision", "recall", "mrr", "ndcg"];
  const rows: {
    label: string;
    metric: string;
    vsKeyword: number | null;
    vsSemantic: number | null;
    ppKeyword: number | null;
    ppSemantic: number | null;
  }[] = [];

  for (const cfg of ["C", "D"] as const) {
    const deltas = run.baseline_deltas[cfg] || [];
    for (const m of metricsToPlot) {
      const kw = deltas.find((d) => d.baseline_name === "keyword_baseline_A" && d.metric_name === m && d.cutoff_k === cutoffK);
      const sem = deltas.find((d) => d.baseline_name === "semantic_baseline_B" && d.metric_name === m && d.cutoff_k === cutoffK);
      if (kw || sem) {
        rows.push({
          label: `${cfg} ${m.toUpperCase()}`,
          metric: m,
          vsKeyword: kw?.relative_pct_change ?? null,
          vsSemantic: sem?.relative_pct_change ?? null,
          ppKeyword: kw?.percentage_point_diff ?? null,
          ppSemantic: sem?.percentage_point_diff ?? null,
        });
      }
    }
  }

  const maxAbs = Math.max(
    10,
    ...rows.flatMap((r) => [Math.abs(r.vsKeyword ?? 0), Math.abs(r.vsSemantic ?? 0)])
  );
  const bound = Math.min(200, Math.ceil(maxAbs * 1.15));

  const width = 760;
  const height = 310;
  const margin = { top: 24, right: 20, bottom: 58, left: 60 };
  const plotW = width - margin.left - margin.right;
  const plotH = height - margin.top - margin.bottom;
  const zeroY = margin.top + plotH / 2;
  const groupW = plotW / Math.max(1, rows.length);

  return (
    <FigureCard
      figureNumber="Figure 6"
      title={`Relative Improvement (%) vs. Baselines at K=${cutoffK}`}
      caption="Relative percentage change of Hybrid RRF (C) and Hybrid RRF + Reranking (D) over Keyword (A) and Semantic (B) baselines. Values below 0% indicate regressions honestly."
      queryCountLabel={`Eligible queries: n = ${run.eligible_queries} | Hover bars for percentage-point (pp) deltas`}
      filename={`figure-6-relative-improvement-k${cutoffK}.png`}
      svgRef={svgRef}
      legendItems={[
        { label: "vs. Keyword Baseline (A)", color: "#6366f1" },
        { label: "vs. Semantic Baseline (B)", color: "#0ea5e9" },
      ]}
    >
      {rows.length === 0 ? (
        <p className="py-8 text-center text-xs text-slate-500">
          Run both a Hybrid configuration (C or D) and a Baseline (A or B) together to compute relative comparisons.
        </p>
      ) : (
        <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className="h-auto w-full max-w-[760px]" role="img" aria-label="Relative Baseline Improvement">
          <rect x={0} y={0} width={width} height={height} fill="#ffffff" rx={8} />
          {[-bound, -bound / 2, 0, bound / 2, bound].map((tick) => {
            const y = zeroY - (tick / bound) * (plotH / 2);
            return (
              <g key={tick}>
                <line x1={margin.left} y1={y} x2={width - margin.right} y2={y} stroke={tick === 0 ? "#334155" : "#e2e8f0"} strokeWidth={tick === 0 ? 1.5 : 1} />
                <text x={margin.left - 8} y={y + 4} textAnchor="end" fontSize={10} fill="#475569">
                  {tick > 0 ? `+${Math.round(tick)}%` : `${Math.round(tick)}%`}
                </text>
              </g>
            );
          })}
          {rows.map((r, idx) => {
            const gx = margin.left + idx * groupW;
            const barW = Math.min(20, (groupW - 14) / 2);
            const entries = [
              { val: r.vsKeyword, pp: r.ppKeyword, color: "#6366f1", name: "vs Keyword (A)", ox: gx + groupW / 2 - barW - 2 },
              { val: r.vsSemantic, pp: r.ppSemantic, color: "#0ea5e9", name: "vs Semantic (B)", ox: gx + groupW / 2 + 2 },
            ];
            return (
              <g key={r.label}>
                <text
                  x={gx + groupW / 2}
                  y={height - 18}
                  textAnchor="middle"
                  fontSize={9.5}
                  fill="#1e293b"
                >
                  {r.label}
                </text>
                {entries.map((ent) => {
                  if (ent.val === null) return null;
                  const val = ent.val;
                  const clamped = Math.max(-bound, Math.min(bound, val));
                  const bh = Math.abs(clamped / bound) * (plotH / 2);
                  const by = clamped >= 0 ? zeroY - bh : zeroY;
                  return (
                    <rect
                      key={ent.name}
                      x={ent.ox}
                      y={by}
                      width={barW}
                      height={Math.max(1.5, bh)}
                      rx={2}
                      fill={val < 0 ? "#ef4444" : ent.color}
                      onMouseEnter={() =>
                        setTooltip({
                          x: ent.ox + barW / 2,
                          y: by,
                          lines: [
                            `${r.label} (${ent.name})`,
                            `Relative: ${val >= 0 ? "+" : ""}${val.toFixed(1)}%`,
                            `Delta: ${ent.pp !== null ? `${ent.pp >= 0 ? "+" : ""}${ent.pp.toFixed(2)} pp` : "N/A"}`,
                          ],
                        })
                      }
                      onMouseLeave={() => setTooltip(null)}
                    />
                  );
                })}
              </g>
            );
          })}
          <SvgTooltip tooltip={tooltip} />
        </svg>
      )}
    </FigureCard>
  );
}

export function HistoricalComparisonFigure({ compare }: { compare: BenchmarkCompareResponse }) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);

  const runs = compare.runs;
  const configs = CONFIG_ORDER.filter((c) => compare.points.some((p) => p.config_code === c));

  const maxLat = Math.max(1, ...compare.points.map((p) => p.mean_latency_ms));
  const latYMax = maxLat * 1.15;

  const width = 760;
  const height = 310;

  const renderTrendPanel = (
    title: string,
    offsetX: number,
    panelW: number,
    yLabel: string,
    getVal: (cfg: BenchmarkConfigCode, runId: string) => number | null,
    yMax: number,
    isMs: boolean
  ) => {
    const padL = 48;
    const padR = 16;
    const padT = 32;
    const padB = 48;
    const pw = panelW - padL - padR;
    const ph = height - padT - padB;
    return (
      <g transform={`translate(${offsetX}, 0)`}>
        <text x={padL + pw / 2} y={18} textAnchor="middle" fontSize={12} fontWeight={700} fill="#1e293b">
          {title}
        </text>
        {[0, 0.25, 0.5, 0.75, 1.0].map((frac) => {
          const val = yMax * frac;
          const y = padT + ph * (1 - frac);
          return (
            <g key={frac}>
              <line x1={padL} y1={y} x2={panelW - padR} y2={y} stroke="#e2e8f0" />
              <text x={padL - 6} y={y + 3.5} textAnchor="end" fontSize={9.5} fill="#475569">
                {isMs ? val.toFixed(0) : val.toFixed(2)}
              </text>
            </g>
          );
        })}
        <text x={14} y={padT + ph / 2} transform={`rotate(-90 14 ${padT + ph / 2})`} textAnchor="middle" fontSize={10} fill="#334155">
          {yLabel}
        </text>
        {runs.map((r, rIdx) => {
          const x = runs.length <= 1 ? padL + pw / 2 : padL + (rIdx / (runs.length - 1)) * pw;
          return (
            <text key={r.id} x={x} y={height - 18} textAnchor="middle" fontSize={9.5} fill="#334155">
              #{rIdx + 1} (v{r.dataset_version})
            </text>
          );
        })}
        {configs.map((cfg) => {
          const pts = runs
            .map((r, rIdx) => {
              const val = getVal(cfg, r.id);
              if (val === null) return null;
              const x = runs.length <= 1 ? padL + pw / 2 : padL + (rIdx / (runs.length - 1)) * pw;
              const y = padT + ph * (1 - Math.min(1, val / yMax));
              return { x, y, val, runIdx: rIdx + 1, dsName: r.dataset_name };
            })
            .filter((p): p is { x: number; y: number; val: number; runIdx: number; dsName: string } => p !== null);

          if (pts.length === 0) return null;
          const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x},${p.y}`).join(" ");
          return (
            <g key={cfg}>
              <path d={d} fill="none" stroke={CONFIG_META[cfg].color} strokeWidth={2.2} />
              {pts.map((p) => (
                <circle
                  key={`${cfg}-${p.runIdx}`}
                  cx={p.x}
                  cy={p.y}
                  r={4.2}
                  fill={CONFIG_META[cfg].color}
                  stroke="#ffffff"
                  strokeWidth={1.2}
                  onMouseEnter={() =>
                    setTooltip({
                      x: offsetX + p.x,
                      y: p.y,
                      lines: [
                        `Run #${p.runIdx} — ${p.dsName}`,
                        CONFIG_META[cfg].shortLabel,
                        isMs ? `Mean latency: ${p.val.toFixed(2)} ms` : `nDCG@${compare.cutoff_k}: ${p.val.toFixed(4)}`,
                      ],
                    })
                  }
                  onMouseLeave={() => setTooltip(null)}
                />
              ))}
            </g>
          );
        })}
      </g>
    );
  };

  return (
    <FigureCard
      figureNumber="Figure 7"
      title={`Historical Benchmark Comparison (${runs.length} Runs, K=${compare.cutoff_k})`}
      caption="Chronological comparison of retrieval quality (nDCG@K) and average latency (ms) across selected historical experiments."
      queryCountLabel={`Compared runs: ${runs.length} chronological snapshots`}
      filename={`figure-7-historical-k${compare.cutoff_k}.png`}
      svgRef={svgRef}
      legendItems={configs.map((c) => ({ label: CONFIG_META[c].shortLabel, color: CONFIG_META[c].color }))}
    >
      <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className="h-auto w-full max-w-[760px]" role="img" aria-label="Historical Benchmark Comparison">
        <rect x={0} y={0} width={width} height={height} fill="#ffffff" rx={8} />
        {renderTrendPanel(
          `nDCG@${compare.cutoff_k} Across Runs`,
          0,
          380,
          "nDCG (0.0 – 1.0)",
          (cfg, rid) => compare.points.find((p) => p.config_code === cfg && p.run_id === rid)?.ndcg ?? null,
          1.0,
          false
        )}
        {renderTrendPanel(
          "Mean Retrieval Latency Across Runs",
          380,
          380,
          "Latency (ms)",
          (cfg, rid) => compare.points.find((p) => p.config_code === cfg && p.run_id === rid)?.mean_latency_ms ?? null,
          latYMax,
          true
        )}
        <SvgTooltip tooltip={tooltip} />
      </svg>
    </FigureCard>
  );
}
