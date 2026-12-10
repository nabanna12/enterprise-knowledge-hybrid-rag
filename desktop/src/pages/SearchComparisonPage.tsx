import {
  CheckCircle2,
  Clock,
  Eye,
  GitCompareArrows,
  Scale,
  Search,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  COMPARISON_METHOD_META,
  LiveLatencyComparisonChart,
  LiveMetricsGroupedChart,
  RelevantChunkRankChart,
} from "../components/evaluation/SearchComparisonCharts";
import { useApp } from "../contexts/AppContext";
import type {
  ComparisonMethodKey,
  KnowledgeSource,
  LiveComparisonDetail,
  LiveComparisonHistoryItem,
  LiveComparisonHit,
} from "../types/api";

const METHOD_ORDER: ComparisonMethodKey[] = ["keyword", "semantic", "hybrid"];

const GRADE_CONTROLS = [
  { grade: 0, label: "Not relevant" },
  { grade: 1, label: "Partial" },
  { grade: 2, label: "Relevant" },
  { grade: 3, label: "Highly rel" },
];

function relevanceBadgeClass(grade: number | null): string {
  if (grade === null) return "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300";
  if (grade === 0) return "bg-rose-500/15 text-rose-700 dark:text-rose-300";
  if (grade === 1) return "bg-amber-500/15 text-amber-700 dark:text-amber-300";
  if (grade === 2) return "bg-sky-500/15 text-sky-700 dark:text-sky-300";
  return "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
}

function HitCard({
  hit,
  methodLatencyMs,
  onPreview,
  onGrade,
  onClearGrade,
  savingChunkId,
}: {
  hit: LiveComparisonHit;
  methodLatencyMs: number;
  onPreview: (docId: string) => void;
  onGrade: (hit: { chunk_id: string; document_id: string }, grade: number) => void;
  onClearGrade: (chunkId: string) => void;
  savingChunkId: string | null;
}) {
  const [expanded, setExpanded] = useState(false);

  return (
    <article className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded bg-brand-600 px-1.5 py-0.5 text-[11px] font-bold text-white">
              #{hit.rank}
            </span>
            <h4 className="truncate text-xs font-semibold text-slate-900 dark:text-slate-100">
              {hit.file_name}
            </h4>
          </div>
          <p className="mt-1 font-mono text-[10px] text-slate-500 dark:text-slate-400" title={hit.chunk_id}>
            Chunk {hit.chunk_index} · ID {hit.chunk_id.slice(0, 8)}…
            {hit.page_number !== null ? ` · p.${hit.page_number}` : ""}
          </p>
        </div>

        <button
          type="button"
          onClick={() => onPreview(hit.document_id)}
          className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-0.5 text-[11px] font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <Eye className="h-3 w-3" />
          Preview
        </button>
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
        <span className="rounded bg-white px-2 py-0.5 font-mono font-semibold text-slate-800 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-200 dark:ring-slate-700">
          {hit.raw_score.toFixed(4)}
        </span>
        <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[10px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
          {hit.score_type}
        </span>
        <span className="inline-flex items-center gap-1 text-[10px] text-slate-500 dark:text-slate-400">
          <Clock className="h-3 w-3" />
          {methodLatencyMs.toFixed(1)} ms
        </span>
      </div>

      {(hit.rrf_score !== null || hit.keyword_score !== null || hit.vector_score !== null) &&
        hit.matched_by.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1 text-[10px] text-slate-500 dark:text-slate-400">
            {hit.keyword_score !== null && <span>kw:{hit.keyword_score.toFixed(4)}</span>}
            {hit.vector_score !== null && <span>cos:{hit.vector_score.toFixed(4)}</span>}
            {hit.rrf_score !== null && <span>rrf:{hit.rrf_score.toFixed(4)}</span>}
            {hit.rerank_score !== null && <span>rerank:{hit.rerank_score.toFixed(3)}</span>}
          </div>
        )}

      <p className="mt-2 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
        {expanded ? hit.content : hit.excerpt}
      </p>
      {hit.content.length > hit.excerpt.length && (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="mt-1 text-[11px] font-medium text-brand-600 hover:underline dark:text-brand-400"
        >
          {expanded ? "Show snippet" : "Show full chunk"}
        </button>
      )}

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-slate-200 pt-2 dark:border-slate-800">
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${relevanceBadgeClass(hit.relevance_grade)}`}>
          {hit.relevance_grade !== null
            ? `Grade ${hit.relevance_grade}: ${hit.relevance_label}`
            : "Unlabeled"}
        </span>

        <div className="flex items-center gap-1" role="group" aria-label={`Rate chunk ${hit.chunk_id}`}>
          {GRADE_CONTROLS.map((opt) => (
            <button
              key={opt.grade}
              type="button"
              disabled={savingChunkId === hit.chunk_id}
              onClick={() => onGrade(hit, opt.grade)}
              title={`${opt.grade} = ${opt.label}`}
              className={`rounded px-1.5 py-0.5 text-[10px] font-semibold transition ${
                hit.relevance_grade === opt.grade
                  ? "bg-brand-600 text-white"
                  : "border border-slate-300 text-slate-600 hover:bg-slate-200 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {opt.grade}
            </button>
          ))}
          {hit.relevance_grade !== null && (
            <button
              type="button"
              disabled={savingChunkId === hit.chunk_id}
              onClick={() => onClearGrade(hit.chunk_id)}
              className="rounded px-1 text-[10px] text-slate-500 hover:text-rose-600"
              title="Clear relevance label"
            >
              ×
            </button>
          )}
        </div>
      </div>
    </article>
  );
}

export function SearchComparisonPage() {
  const { api, apiToken, openDocumentPreview } = useApp();

  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState<5 | 10>(5);
  const [sourceId, setSourceId] = useState("");
  const [extension, setExtension] = useState("");
  const [sources, setSources] = useState<KnowledgeSource[]>([]);

  const [comparison, setComparison] = useState<LiveComparisonDetail | null>(null);
  const [history, setHistory] = useState<LiveComparisonHistoryItem[]>([]);
  const [metricsCutoff, setMetricsCutoff] = useState<5 | 10>(5);

  const [running, setRunning] = useState(false);
  const [savingChunkId, setSavingChunkId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshHistory = useCallback(async () => {
    if (!apiToken) return;
    try {
      const list = await api.listLiveSearchComparisons(30, 0);
      setHistory(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load saved search comparison history.");
    }
  }, [api, apiToken]);

  useEffect(() => {
    if (!apiToken) return;
    api.listSources().then(setSources).catch(() => undefined);
    void refreshHistory();
  }, [api, apiToken, refreshHistory]);

  const handleCompare = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setRunning(true);
    setError(null);
    try {
      const detail = await api.executeLiveSearchComparison({
        query: query.trim(),
        top_k: topK,
        filters: {
          source_ids: sourceId ? [sourceId] : undefined,
          file_extensions: extension ? [extension] : undefined,
        },
      });
      setComparison(detail);
      setMetricsCutoff(5);
      await refreshHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Live search comparison failed.");
    } finally {
      setRunning(false);
    }
  };

  const handleLoadHistoryItem = async (id: string) => {
    setError(null);
    try {
      const detail = await api.getLiveSearchComparison(id);
      setComparison(detail);
      setQuery(detail.query_text);
      setTopK(detail.top_k === 10 ? 10 : 5);
      setMetricsCutoff(5);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load saved comparison.");
    }
  };

  const handleDeleteHistoryItem = async (id: string) => {
    setError(null);
    try {
      await api.deleteLiveSearchComparison(id);
      if (comparison?.id === id) {
        setComparison(null);
      }
      await refreshHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete saved comparison.");
    }
  };

  const handleGradeChunk = async (
    target: { chunk_id: string; document_id: string },
    grade: number
  ) => {
    if (!comparison) return;
    setSavingChunkId(target.chunk_id);
    setError(null);
    try {
      const updated = await api.upsertLiveComparisonLabel(comparison.id, {
        chunk_id: target.chunk_id,
        document_id: target.document_id,
        relevance_grade: grade,
      });
      setComparison(updated);
      await refreshHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save relevance grade.");
    } finally {
      setSavingChunkId(null);
    }
  };

  const handleClearGrade = async (chunkId: string) => {
    if (!comparison) return;
    setSavingChunkId(chunkId);
    setError(null);
    try {
      const updated = await api.deleteLiveComparisonLabel(comparison.id, chunkId);
      setComparison(updated);
      await refreshHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove relevance grade.");
    } finally {
      setSavingChunkId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-2xl font-bold">
            <GitCompareArrows className="h-6 w-6 text-brand-600" />
            Live Query-Wise Search Comparison
          </h2>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Execute one heading or query independently across Keyword Search, Semantic Search, and Hybrid Search (RRF + Cross-Encoder Reranking) with shared corpus filters and verified 0–3 evaluation.
          </p>
        </div>
      </div>

      {/* Query Form */}
      <form
        onSubmit={(e) => void handleCompare(e)}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              required
              placeholder="Enter a document heading, exact term, or natural-language question..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </div>
          <button
            type="submit"
            disabled={running}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
          >
            <GitCompareArrows className="h-4 w-4" />
            {running ? "Comparing..." : "Compare Search Methods"}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span className="inline-flex items-center gap-1 text-slate-500">
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Shared Fair-Comparison Settings:
          </span>

          <div className="inline-flex overflow-hidden rounded-lg border border-slate-300 dark:border-slate-700">
            {([5, 10] as const).map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => setTopK(k)}
                className={`px-3 py-1 font-semibold ${
                  topK === k
                    ? "bg-brand-600 text-white"
                    : "bg-white text-slate-700 hover:bg-slate-100 dark:bg-slate-950 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                Top {k}
              </button>
            ))}
          </div>

          <select
            aria-label="Filter by folder"
            value={sourceId}
            onChange={(e) => setSourceId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
          >
            <option value="">All Folders</option>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by extension"
            value={extension}
            onChange={(e) => setExtension(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-950"
          >
            <option value="">All Extensions</option>
            <option value=".pdf">.pdf</option>
            <option value=".docx">.docx</option>
            <option value=".txt">.txt</option>
            <option value=".md">.md</option>
            <option value=".xlsx">.xlsx</option>
          </select>

          <span className="ml-auto text-[11px] text-slate-500 dark:text-slate-400">
            Identical query · Identical corpus & filters · Independent raw score scales
          </span>
        </div>
      </form>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-600 dark:text-rose-300">
          {error}
        </div>
      )}

      {/* Main Comparison Workspace vs Empty State */}
      {!comparison ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
          Enter any search heading or question above and click <strong>Compare Search Methods</strong> to run Keyword, Semantic, and Hybrid retrieval side-by-side and inspect actual results.
        </div>
      ) : (
        <>
          {/* Evaluation Sufficiency & Honest Best-Performing Method Banner */}
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Scale className="h-4 w-4 text-brand-600" />
                  <h3 className="text-sm font-semibold">
                    Query: “{comparison.query_text}”
                  </h3>
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium dark:bg-slate-800">
                    Top-{comparison.top_k}
                  </span>
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {comparison.evaluation.sufficiency_reason}
                </p>
                {comparison.evaluation.coverage_warning && (
                  <p className="text-xs font-medium text-amber-700 dark:text-amber-300">
                    {comparison.evaluation.coverage_warning}
                  </p>
                )}
              </div>

              {comparison.evaluation.evaluation_sufficient && (
                <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs">
                  <div className="flex items-center gap-1.5 font-semibold text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 className="h-4 w-4" />
                    {comparison.evaluation.best_method
                      ? `Best-Performing Method: ${COMPARISON_METHOD_META[comparison.evaluation.best_method].label}`
                      : comparison.evaluation.is_tie
                        ? "Best-Performing Method: Quality Tie"
                        : "Best-Performing Method: None Retrieved Relevant"}
                  </div>
                  {comparison.evaluation.winner_summary && (
                    <p className="mt-0.5 text-[11px] text-emerald-800 dark:text-emerald-200">
                      {comparison.evaluation.winner_summary}
                    </p>
                  )}
                </div>
              )}
            </div>
          </section>

          {/* Three Clearly Separated Method Panels */}
          <section className="grid grid-cols-1 gap-4 xl:grid-cols-3">
            {METHOD_ORDER.map((mKey) => {
              const panel = comparison.methods[mKey];
              const m5 = panel.metrics_at_5;
              const isBest = comparison.evaluation.best_method === mKey;
              return (
                <div
                  key={mKey}
                  data-testid={`panel-${mKey}`}
                  className={`flex flex-col rounded-xl border bg-white p-4 shadow-sm dark:bg-slate-900 ${
                    isBest
                      ? "border-emerald-500 ring-1 ring-emerald-500/30"
                      : "border-slate-200 dark:border-slate-800"
                  }`}
                >
                  <div className="border-b border-slate-200 pb-3 dark:border-slate-800">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-bold">{panel.display_name}</h3>
                        <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                          {panel.algorithm_label}
                        </p>
                      </div>
                      <span
                        className="rounded-full px-2 py-0.5 text-[10px] font-semibold text-white"
                        style={{ backgroundColor: COMPARISON_METHOD_META[mKey].color }}
                      >
                        {panel.latency_ms.toFixed(1)} ms
                      </span>
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-600 dark:text-slate-300">
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium dark:bg-slate-800">
                        Score: {panel.score_type}
                      </span>
                      <span>{panel.total_results} results</span>
                    </div>
                    <p className="mt-1.5 text-[10px] italic text-slate-500 dark:text-slate-400">
                      {panel.score_scale_note}
                    </p>

                    {m5 && (
                      <div className="mt-2 grid grid-cols-5 gap-1 rounded-lg bg-slate-50 p-1.5 text-center text-[10px] dark:bg-slate-950">
                        <div>
                          <div className="text-slate-500">P@5</div>
                          <div className="font-bold">{m5.precision.toFixed(2)}</div>
                        </div>
                        <div>
                          <div className="text-slate-500">R@5</div>
                          <div className="font-bold">{m5.recall.toFixed(2)}</div>
                        </div>
                        <div>
                          <div className="text-slate-500">F1@5</div>
                          <div className="font-bold">{m5.f1.toFixed(2)}</div>
                        </div>
                        <div>
                          <div className="text-slate-500">MRR@5</div>
                          <div className="font-bold">{m5.mrr.toFixed(2)}</div>
                        </div>
                        <div>
                          <div className="text-slate-500">nDCG@5</div>
                          <div className="font-bold">{m5.ndcg.toFixed(2)}</div>
                        </div>
                      </div>
                    )}
                  </div>

                  <div className="mt-3 flex-1 space-y-2.5">
                    {panel.hits.length === 0 ? (
                      <div className="rounded-lg border border-dashed border-slate-300 p-5 text-center text-xs text-slate-500 dark:border-slate-700">
                        No matching chunks returned by {panel.display_name}.
                      </div>
                    ) : (
                      panel.hits.map((hit) => (
                        <HitCard
                          key={`${mKey}-${hit.chunk_id}`}
                          hit={hit}
                          methodLatencyMs={panel.latency_ms}
                          onPreview={openDocumentPreview}
                          onGrade={handleGradeChunk}
                          onClearGrade={handleClearGrade}
                          savingChunkId={savingChunkId}
                        />
                      ))
                    )}
                  </div>
                </div>
              );
            })}
          </section>

          {/* Top-5 Side-by-Side Comparison Table */}
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h3 className="text-sm font-semibold">Top-5 Retrieved Chunks Side-by-Side Table</h3>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Rank-by-rank comparison across Keyword, Semantic, and Hybrid (raw algorithm scores remain unnormalized in native units).
            </p>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-[11px] uppercase text-slate-500 dark:border-slate-800">
                    <th className="py-2 pr-3">Rank</th>
                    <th className="py-2 pr-3">Keyword Search (FTS)</th>
                    <th className="py-2 pr-3">Semantic Search (pgvector)</th>
                    <th className="py-2">Hybrid (RRF + Rerank)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {comparison.top5_table.map((row) => (
                    <tr key={row.rank}>
                      <td className="py-2.5 pr-3 font-mono font-bold">#{row.rank}</td>
                      {METHOD_ORDER.map((mKey) => {
                        const cell = row[mKey];
                        if (!cell) {
                          return (
                            <td key={mKey} className="py-2.5 pr-3 text-slate-400">
                              —
                            </td>
                          );
                        }
                        return (
                          <td key={mKey} className="py-2.5 pr-3 align-top">
                            <div className="font-semibold text-slate-900 dark:text-slate-100">
                              {cell.file_name}
                            </div>
                            <div className="font-mono text-[10px] text-slate-500">
                              c{cell.chunk_index} ({cell.chunk_id.slice(0, 8)}…) · {cell.raw_score.toFixed(4)}
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-1">
                              <span className="text-[10px] text-slate-500">{cell.score_type}</span>
                              {cell.relevance_grade !== null && (
                                <span
                                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${relevanceBadgeClass(cell.relevance_grade)}`}
                                >
                                  G{cell.relevance_grade}
                                </span>
                              )}
                            </div>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Comparative Visualizations */}
          <section className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-bold">Comparative Performance & Latency Graphs</h3>
              {comparison.top_k === 10 && (
                <div className="inline-flex overflow-hidden rounded-lg border border-slate-300 text-xs dark:border-slate-700">
                  {([5, 10] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setMetricsCutoff(k)}
                      className={`px-3 py-1 font-semibold ${
                        metricsCutoff === k
                          ? "bg-brand-600 text-white"
                          : "bg-white text-slate-700 dark:bg-slate-950 dark:text-slate-300"
                      }`}
                    >
                      Metrics @{k}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <LiveMetricsGroupedChart comparison={comparison} cutoffK={metricsCutoff} />
              <LiveLatencyComparisonChart comparison={comparison} />
            </div>

            <RelevantChunkRankChart comparison={comparison} />
          </section>

          {/* Dedicated Deduplicated Relevance Labeling Interface */}
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h3 className="text-sm font-semibold">
              Manual Relevance Labeling Interface (Unique Retrieved Chunks: {comparison.unique_candidates.length})
            </h3>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Grade each unique chunk once (0 = Not relevant, 1 = Partially relevant, 2 = Relevant, 3 = Highly relevant). Metrics@5 and rank plots recalculate immediately from verified human judgments.
            </p>
            <div className="mt-3 space-y-2">
              {comparison.unique_candidates.map((cand) => (
                <div
                  key={cand.chunk_id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold">{cand.file_name}</span>
                      <span className="font-mono text-[10px] text-slate-500">
                        Chunk {cand.chunk_index} ({cand.chunk_id.slice(0, 8)}…)
                      </span>
                      <span className="text-[10px] text-slate-500">
                        Keyword: {cand.keyword_rank ? `#${cand.keyword_rank}` : "—"} · Semantic:{" "}
                        {cand.semantic_rank ? `#${cand.semantic_rank}` : "—"} · Hybrid:{" "}
                        {cand.hybrid_rank ? `#${cand.hybrid_rank}` : "—"}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-slate-600 dark:text-slate-300">
                      {cand.excerpt}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-1">
                    {GRADE_CONTROLS.map((opt) => (
                      <button
                        key={opt.grade}
                        type="button"
                        disabled={savingChunkId === cand.chunk_id}
                        onClick={() => void handleGradeChunk(cand, opt.grade)}
                        className={`rounded-lg px-2 py-1 text-[11px] font-semibold transition ${
                          cand.relevance_grade === opt.grade
                            ? "bg-brand-600 text-white"
                            : "border border-slate-300 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                        }`}
                      >
                        {opt.grade}: {opt.label}
                      </button>
                    ))}
                    {cand.relevance_grade !== null && (
                      <button
                        type="button"
                        disabled={savingChunkId === cand.chunk_id}
                        onClick={() => void handleClearGrade(cand.chunk_id)}
                        className="rounded-lg border border-rose-300 px-2 py-1 text-[11px] text-rose-600 hover:bg-rose-50 dark:border-rose-900 dark:hover:bg-rose-950"
                      >
                        Clear
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </>
      )}

      {/* Saved Query-Wise Comparison History */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h3 className="text-sm font-semibold">Saved Query-Wise Comparison History</h3>
        <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
          Reload previous queries, latency profiles, and verified ground-truth relevance judgments.
        </p>

        {history.length === 0 ? (
          <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
            No saved query-wise comparisons yet.
          </p>
        ) : (
          <div className="mt-3 space-y-2">
            {history.map((item) => (
              <div
                key={item.id}
                className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border p-2.5 text-xs ${
                  comparison?.id === item.id
                    ? "border-brand-500 bg-brand-500/5"
                    : "border-slate-200 dark:border-slate-800"
                }`}
              >
                <button
                  type="button"
                  onClick={() => void handleLoadHistoryItem(item.id)}
                  className="min-w-0 flex-1 text-left"
                >
                  <div className="truncate font-semibold text-slate-900 dark:text-slate-100">
                    {item.query_text}
                  </div>
                  <div className="mt-0.5 flex flex-wrap gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                    <span>Top-{item.top_k}</span>
                    <span>KW {item.keyword_latency_ms.toFixed(1)}ms</span>
                    <span>Sem {item.semantic_latency_ms.toFixed(1)}ms</span>
                    <span>Hyb {item.hybrid_latency_ms.toFixed(1)}ms</span>
                    <span>{item.labeled_chunks_count} labeled ({item.positive_relevant_count} relevant)</span>
                    {item.evaluation_sufficient && item.best_method && (
                      <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                        Winner: {COMPARISON_METHOD_META[item.best_method].shortLabel}
                      </span>
                    )}
                    {item.evaluation_sufficient && item.is_tie && (
                      <span className="font-semibold text-sky-600 dark:text-sky-400">
                        Winner: Tie
                      </span>
                    )}
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => void handleDeleteHistoryItem(item.id)}
                  aria-label={`Delete comparison ${item.query_text}`}
                  className="rounded p-1.5 text-slate-400 hover:bg-rose-500/10 hover:text-rose-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
