import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Download,
  FileJson,
  FileSpreadsheet,
  FlaskConical,
  Layers,
  Play,
  Plus,
  Search,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  CategoryPerformanceFigure,
  CONFIG_META,
  HistoricalComparisonFigure,
  LatencyComparisonFigure,
  NormalizedGroupedBarFigure,
  PrecisionRecallCurvesFigure,
  RelativeImprovementFigure,
} from "../components/evaluation/RetrievalCharts";
import { useApp } from "../contexts/AppContext";
import type {
  BenchmarkCompareResponse,
  BenchmarkConfigCode,
  BenchmarkProgress,
  BenchmarkQueryResult,
  BenchmarkRunDetail,
  BenchmarkRunListItem,
  CandidateChunkItem,
  CorpusReadiness,
  EvalDatasetDetail,
  EvalDatasetSummary,
  EvalQueryCategory,
  EvalQueryItem,
  SuggestedQueryItem,
} from "../types/api";

const CATEGORIES: { value: EvalQueryCategory; label: string }[] = [
  { value: "exact_keyword", label: "Exact Keyword" },
  { value: "semantic_paraphrased", label: "Semantic / Paraphrased" },
  { value: "technical", label: "Technical" },
  { value: "multi_concept", label: "Multi-Concept" },
  { value: "unanswerable", label: "Unanswerable" },
];

const GRADE_OPTIONS = [
  { grade: 0, short: "0", label: "Not relevant" },
  { grade: 1, short: "1", label: "Partial" },
  { grade: 2, short: "2", label: "Relevant" },
  { grade: 3, short: "3", label: "Highly rel" },
];

function triggerTextDownload(filename: string, content: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function EvaluationPage() {
  const { api, apiToken } = useApp();
  const [activeTab, setActiveTab] = useState<"dashboard" | "datasets">("dashboard");
  const [readiness, setReadiness] = useState<CorpusReadiness | null>(null);
  const [datasets, setDatasets] = useState<EvalDatasetSummary[]>([]);
  const [selectedDatasetId, setSelectedDatasetId] = useState<string>("");
  const [datasetDetail, setDatasetDetail] = useState<EvalDatasetDetail | null>(null);

  const [runs, setRuns] = useState<BenchmarkRunListItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [selectedRun, setSelectedRun] = useState<BenchmarkRunDetail | null>(null);
  const [queryResults, setQueryResults] = useState<BenchmarkQueryResult[]>([]);
  const [inspectedQueryCode, setInspectedQueryCode] = useState<string | null>(null);

  // Visualization controls
  const [cutoffK, setCutoffK] = useState<number>(5);
  const [categoryFilter, setCategoryFilter] = useState<string>("__all__");
  const [catChartMetric, setCatChartMetric] = useState<"ndcg" | "precision" | "recall" | "f1" | "mrr">("ndcg");

  // Historical compare
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareResult, setCompareResult] = useState<BenchmarkCompareResponse | null>(null);

  // Benchmark execution settings
  const [selectedConfigs, setSelectedConfigs] = useState<BenchmarkConfigCode[]>(["A", "B", "C", "D"]);
  const [repetitions, setRepetitions] = useState<number>(3);
  const [warmupEnabled, setWarmupEnabled] = useState<boolean>(true);
  const [runningBench, setRunningBench] = useState<boolean>(false);
  const [liveProgress, setLiveProgress] = useState<BenchmarkProgress | null>(null);

  // Dataset / Query / Labeling forms
  const [newDatasetName, setNewDatasetName] = useState("");
  const [newDatasetDesc, setNewDatasetDesc] = useState("");
  const [newQueryText, setNewQueryText] = useState("");
  const [newQueryCategory, setNewQueryCategory] = useState<EvalQueryCategory>("exact_keyword");
  const [newQueryNotes, setNewQueryNotes] = useState("");
  const [activeLabelQuery, setActiveLabelQuery] = useState<EvalQueryItem | null>(null);
  const [candidateChunks, setCandidateChunks] = useState<CandidateChunkItem[]>([]);
  const [loadingCandidates, setLoadingCandidates] = useState(false);
  const [suggestions, setSuggestions] = useState<SuggestedQueryItem[]>([]);
  const [importJsonText, setImportJsonText] = useState("");
  const [showImportBox, setShowImportBox] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadRunDetails = useCallback(
    async (runId: string) => {
      if (!runId) {
        setSelectedRun(null);
        setQueryResults([]);
        return;
      }
      const [detail, resultsPage] = await Promise.all([
        api.getBenchmarkRun(runId),
        api.getBenchmarkResults(runId, { limit: 200, offset: 0 }),
      ]);
      setSelectedRun(detail);
      setQueryResults(resultsPage.items);
    },
    [api]
  );

  const loadDatasetDetails = useCallback(
    async (datasetId: string) => {
      if (!datasetId) {
        setDatasetDetail(null);
        setActiveLabelQuery(null);
        return;
      }
      const detail = await api.getEvalDataset(datasetId);
      setDatasetDetail(detail);
      setActiveLabelQuery((prev) =>
        prev ? detail.queries.find((q) => q.id === prev.id) || null : null
      );
    },
    [api]
  );

  const refreshAll = useCallback(async () => {
    if (!apiToken) return;
    setError(null);
    try {
      const [corp, dsList, runsList] = await Promise.all([
        api.getCorpusReadiness(),
        api.listEvalDatasets(),
        api.listBenchmarkRuns({ limit: 50 }),
      ]);
      setReadiness(corp);
      setDatasets(dsList);
      setRuns(runsList.items);

      const nextDsId =
        selectedDatasetId && dsList.some((d) => d.id === selectedDatasetId)
          ? selectedDatasetId
          : dsList[0]?.id || "";
      setSelectedDatasetId(nextDsId);
      if (nextDsId) {
        await loadDatasetDetails(nextDsId);
      } else {
        setDatasetDetail(null);
      }

      const nextRunId =
        selectedRunId && runsList.items.some((r) => r.id === selectedRunId)
          ? selectedRunId
          : runsList.items[0]?.id || "";
      setSelectedRunId(nextRunId);
      if (nextRunId) {
        await loadRunDetails(nextRunId);
      } else {
        setSelectedRun(null);
        setQueryResults([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load evaluation workspace.");
    }
  }, [api, apiToken, loadDatasetDetails, loadRunDetails, selectedDatasetId, selectedRunId]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  // Poll progress cleanly when an async benchmark is active
  useEffect(() => {
    if (!runningBench || !liveProgress?.run_id) return;
    const timer = window.setInterval(async () => {
      try {
        const p = await api.getBenchmarkProgress(liveProgress.run_id);
        setLiveProgress(p);
        if (["completed", "cancelled", "failed"].includes(p.status)) {
          setRunningBench(false);
          setSelectedRunId(liveProgress.run_id);
          await refreshAll();
          await loadRunDetails(liveProgress.run_id);
        }
      } catch {
        // Wait for next poll
      }
    }, 600);
    return () => window.clearInterval(timer);
  }, [api, liveProgress?.run_id, loadRunDetails, refreshAll, runningBench]);

  const handleCreateDataset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newDatasetName.trim()) return;
    setError(null);
    setNotice(null);
    try {
      const created = await api.createEvalDataset({
        name: newDatasetName.trim(),
        description: newDatasetDesc.trim() || null,
      });
      setNewDatasetName("");
      setNewDatasetDesc("");
      setSelectedDatasetId(created.id);
      await refreshAll();
      setNotice(`Created dataset '${created.name}' (v${created.version}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create dataset.");
    }
  };

  const handleAddQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedDatasetId || !newQueryText.trim()) return;
    setError(null);
    try {
      const created = await api.addEvalQuery(selectedDatasetId, {
        query_text: newQueryText.trim(),
        category: newQueryCategory,
        notes: newQueryNotes.trim() || null,
      });
      setNewQueryText("");
      setNewQueryNotes("");
      await refreshAll();
      setActiveLabelQuery(created);
      setNotice(`Added query ${created.query_code}. Inspect candidate chunks below to assign 0–3 grades.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add evaluation query.");
    }
  };

  const handleSearchCandidates = async (q: EvalQueryItem) => {
    setActiveLabelQuery(q);
    setLoadingCandidates(true);
    setError(null);
    try {
      const hits = await api.searchCandidateChunks({
        query_text: q.query_text,
        dataset_id: q.dataset_id,
        query_id: q.id,
        top_k: 12,
        include_semantic: true,
      });
      setCandidateChunks(hits);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to inspect candidate chunks.");
    } finally {
      setLoadingCandidates(false);
    }
  };

  const handleAssignGrade = async (chunk: CandidateChunkItem, grade: number) => {
    if (!selectedDatasetId || !activeLabelQuery) return;
    setError(null);
    try {
      await api.upsertRelevanceLabel(selectedDatasetId, activeLabelQuery.id, {
        chunk_id: chunk.chunk_id,
        document_id: chunk.document_id,
        relevance_grade: grade,
      });
      setCandidateChunks((prev) =>
        prev.map((c) => (c.chunk_id === chunk.chunk_id ? { ...c, existing_grade: grade } : c))
      );
      await loadDatasetDetails(selectedDatasetId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save relevance label.");
    }
  };

  const handleSuggestQueries = async () => {
    setError(null);
    setNotice(null);
    try {
      const res = await api.suggestEvaluationQueries(5);
      setSuggestions(res.suggestions);
      if (res.warnings.length > 0 && res.suggestions.length === 0) {
        setNotice(res.warnings.join(" "));
      } else {
        setNotice(
          `Drafted ${res.suggestions.length} unverified candidate question(s). Human verification & chunk labeling are required before evaluation.`
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to draft suggestions.");
    }
  };

  const handleAcceptSuggestionAsDraft = async (s: SuggestedQueryItem) => {
    if (!selectedDatasetId) return;
    setError(null);
    try {
      const created = await api.addEvalQuery(selectedDatasetId, {
        query_text: s.query_text,
        category: s.category,
        source: "suggested",
        is_verified: false,
        notes: `Draft from ${s.file_name} — requires human verification.`,
      });
      setSuggestions((prev) => prev.filter((item) => item.query_text !== s.query_text));
      await loadDatasetDetails(selectedDatasetId);
      setActiveLabelQuery(created);
      setNotice(`Added unverified draft ${created.query_code}. Review, label chunks, then click Verify.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add draft query.");
    }
  };

  const handleImportDataset = async () => {
    if (!importJsonText.trim()) return;
    setError(null);
    try {
      const parsed = JSON.parse(importJsonText) as Record<string, unknown>;
      const imported = await api.importEvalDataset(parsed);
      setImportJsonText("");
      setShowImportBox(false);
      setSelectedDatasetId(imported.id);
      await refreshAll();
      setNotice(`Imported dataset '${imported.name}' (${imported.validation.total_queries} queries).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid JSON or dataset import error.");
    }
  };

  const handleExportDataset = async () => {
    if (!selectedDatasetId) return;
    try {
      const jsonText = await api.exportEvalDatasetText(selectedDatasetId);
      triggerTextDownload(`evaluation-dataset-${selectedDatasetId.slice(0, 8)}.json`, jsonText, "application/json");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export dataset JSON.");
    }
  };

  const handleRunBenchmark = async () => {
    if (!selectedDatasetId || selectedConfigs.length === 0) return;
    setError(null);
    setNotice(null);
    try {
      const run = await api.runBenchmark({
        dataset_id: selectedDatasetId,
        selected_configs: selectedConfigs,
        top_k: 10,
        candidate_k: 25,
        rrf_k: 60,
        repetitions,
        warmup_enabled: warmupEnabled,
        run_async: true,
      });
      setLiveProgress(run.progress);
      setRunningBench(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to launch benchmark.");
    }
  };

  const handleCancelBenchmark = async () => {
    if (!liveProgress?.run_id) return;
    try {
      const p = await api.cancelBenchmarkRun(liveProgress.run_id);
      setLiveProgress(p);
    } catch {
      // ignore
    }
  };

  const handleCompareRuns = async () => {
    if (compareIds.length < 2) {
      setError("Select at least two benchmark runs to compare.");
      return;
    }
    setError(null);
    try {
      const res = await api.compareBenchmarkRuns(compareIds, cutoffK);
      setCompareResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to compare benchmark runs.");
    }
  };

  const toggleConfig = (cfg: BenchmarkConfigCode) => {
    setSelectedConfigs((prev) =>
      prev.includes(cfg) ? (prev.length > 1 ? prev.filter((c) => c !== cfg) : prev) : [...prev, cfg].sort()
    );
  };

  const activeConfigs = (["A", "B", "C", "D"] as BenchmarkConfigCode[]).filter(
    (c) => Boolean(selectedRun?.config_summaries[c])
  );

  // Build deduplicated query rows grouped by query_code across configs A/B/C/D
  const queryCodesOrder: string[] = [];
  const queryMetaMap: Record<string, { query_text: string; category: string; results: Record<string, BenchmarkQueryResult> }> = {};
  for (const r of queryResults) {
    if (!queryMetaMap[r.query_code]) {
      queryCodesOrder.push(r.query_code);
      queryMetaMap[r.query_code] = { query_text: r.query_text, category: r.category, results: {} };
    }
    queryMetaMap[r.query_code].results[r.config_code] = r;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold">Retrieval Evaluation &amp; Benchmarking</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Experimentally compare PostgreSQL FTS Keyword, pgvector Semantic, Hybrid RRF, and RRF + Cross-Encoder Reranking.
          </p>
        </div>

        <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white p-1 dark:border-slate-800 dark:bg-slate-900">
          <button
            type="button"
            onClick={() => setActiveTab("dashboard")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
              activeTab === "dashboard"
                ? "bg-brand-600 text-white"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            <BarChart3 className="h-3.5 w-3.5" />
            Benchmark &amp; Figures
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("datasets")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
              activeTab === "datasets"
                ? "bg-brand-600 text-white"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            <FlaskConical className="h-3.5 w-3.5" />
            Datasets &amp; Labeling
          </button>
        </div>
      </div>

      {readiness && (
        <div
          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs ${
            readiness.sufficient_for_evaluation
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200"
              : "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200"
          }`}
        >
          <div className="flex items-center gap-2">
            {readiness.sufficient_for_evaluation ? (
              <CheckCircle2 className="h-4 w-4 shrink-0" />
            ) : (
              <AlertTriangle className="h-4 w-4 shrink-0" />
            )}
            <span>
              <strong>Corpus Readiness:</strong> {readiness.indexed_document_count} indexed doc(s),{" "}
              {readiness.indexed_chunk_count} chunk(s), {readiness.embedded_chunk_count} embedding(s).
              {readiness.warnings.length > 0 ? ` ${readiness.warnings.join(" ")}` : ""}
            </span>
          </div>
          {datasetDetail && (
            <span className="font-mono text-[11px]">
              Active Dataset: {datasetDetail.name} (v{datasetDetail.version} · {datasetDetail.validation.verified_queries} verified / {datasetDetail.validation.total_queries} total)
            </span>
          )}
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-brand-500/40 bg-brand-500/10 p-3 text-xs text-brand-800 dark:text-brand-200">
          {notice}
        </div>
      )}

      {activeTab === "dashboard" ? (
        <div className="space-y-6">
          {/* Benchmark Runner & Controls */}
          <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="grid gap-4 lg:grid-cols-4">
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
                Evaluation Dataset
                <select
                  value={selectedDatasetId}
                  onChange={(e) => {
                    setSelectedDatasetId(e.target.value);
                    void loadDatasetDetails(e.target.value);
                  }}
                  aria-label="Evaluation Dataset"
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                >
                  {datasets.length === 0 && <option value="">No datasets created yet</option>}
                  {datasets.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} (v{d.version}, {d.verified_query_count} verified)
                    </option>
                  ))}
                </select>
              </label>

              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
                Repetitions (Measured)
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={repetitions}
                  onChange={(e) => setRepetitions(Number(e.target.value))}
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
              </label>

              <div className="flex flex-col justify-end">
                <label className="inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={warmupEnabled}
                    onChange={(e) => setWarmupEnabled(e.target.checked)}
                  />
                  Isolated warm-up run (excluded from latency stats)
                </label>
                <div className="mt-2 flex flex-wrap gap-2">
                  {(["A", "B", "C", "D"] as BenchmarkConfigCode[]).map((cfg) => (
                    <button
                      key={cfg}
                      type="button"
                      onClick={() => toggleConfig(cfg)}
                      className={`rounded-md border px-2 py-1 text-[11px] font-semibold ${
                        selectedConfigs.includes(cfg)
                          ? "border-brand-600 bg-brand-600 text-white"
                          : "border-slate-300 text-slate-600 dark:border-slate-700 dark:text-slate-300"
                      }`}
                    >
                      {cfg}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex flex-wrap items-end justify-end gap-2">
                {runningBench ? (
                  <button
                    type="button"
                    onClick={() => void handleCancelBenchmark()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700"
                  >
                    <Square className="h-3.5 w-3.5" />
                    Cancel Benchmark
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => void handleRunBenchmark()}
                    disabled={!apiToken || !selectedDatasetId || !readiness?.sufficient_for_evaluation}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
                  >
                    <Play className="h-3.5 w-3.5" />
                    Run Benchmark
                  </button>
                )}
              </div>
            </div>

            {runningBench && liveProgress && (
              <div className="space-y-1.5 rounded-lg border border-brand-500/30 bg-brand-500/5 p-3 text-xs">
                <div className="flex justify-between">
                  <span>
                    Running Config <strong>{liveProgress.current_config || "-"}</strong> · Query{" "}
                    <strong>{liveProgress.current_query_code || "-"}</strong>
                  </span>
                  <span>
                    {liveProgress.completed_steps} / {liveProgress.total_steps} ({liveProgress.percent_complete}%)
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                  <div
                    className="h-full bg-brand-600 transition-all"
                    style={{ width: `${Math.min(100, liveProgress.percent_complete)}%` }}
                  />
                </div>
              </div>
            )}

            {/* Run Selection, Cutoff & Category Filter + Exports */}
            {runs.length > 0 && (
              <div className="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-3 text-xs dark:border-slate-800">
                <label className="flex items-center gap-2">
                  <span className="font-medium text-slate-600 dark:text-slate-300">Active Run:</span>
                  <select
                    value={selectedRunId}
                    onChange={(e) => {
                      setSelectedRunId(e.target.value);
                      void loadRunDetails(e.target.value);
                    }}
                    aria-label="Selected Benchmark Run"
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                  >
                    {runs.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.dataset_name} (v{r.dataset_version}) · {r.status} · {new Date(r.started_at).toLocaleString()}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="flex items-center gap-2">
                  <span className="font-medium text-slate-600 dark:text-slate-300">Cutoff K:</span>
                  <select
                    value={cutoffK}
                    onChange={(e) => setCutoffK(Number(e.target.value))}
                    aria-label="Cutoff K"
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                  >
                    {[1, 3, 5, 10].map((k) => (
                      <option key={k} value={k}>
                        K = {k}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="flex items-center gap-2">
                  <span className="font-medium text-slate-600 dark:text-slate-300">Category:</span>
                  <select
                    value={categoryFilter}
                    onChange={(e) => setCategoryFilter(e.target.value)}
                    aria-label="Query Category Filter"
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="__all__">All Eligible Categories</option>
                    {CATEGORIES.filter((c) => c.value !== "unanswerable").map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </label>

                {selectedRun && (
                  <div className="ml-auto flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        void api
                          .exportBenchmarkCsvText(selectedRun.id)
                          .then((csv) => triggerTextDownload(`benchmark-${selectedRun.id.slice(0, 8)}.csv`, csv, "text/csv"))
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                    >
                      <FileSpreadsheet className="h-3.5 w-3.5" />
                      Export CSV
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void api
                          .exportBenchmarkJsonText(selectedRun.id)
                          .then((js) =>
                            triggerTextDownload(`benchmark-${selectedRun.id.slice(0, 8)}.json`, js, "application/json")
                          )
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                    >
                      <FileJson className="h-3.5 w-3.5" />
                      Export JSON
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void api
                          .exportBenchmarkReportBlob(selectedRun.id, "pdf", cutoffK, compareIds)
                          .then((blob) => {
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement("a");
                            a.href = url;
                            a.download = `benchmark-report-${selectedRun.id.slice(0, 8)}.pdf`;
                            a.click();
                            URL.revokeObjectURL(url);
                          })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Academic PDF
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void api
                          .exportBenchmarkReportBlob(selectedRun.id, "markdown", cutoffK, compareIds)
                          .then((blob) => blob.text())
                          .then((md) =>
                            triggerTextDownload(`benchmark-report-${selectedRun.id.slice(0, 8)}.md`, md, "text/markdown")
                          )
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Academic MD
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Empty State Before First Benchmark */}
          {!selectedRun ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center dark:border-slate-700 dark:bg-slate-900">
              <Layers className="mx-auto h-10 w-10 text-slate-400" />
              <h3 className="mt-3 text-base font-semibold">No Benchmark Runs Recorded Yet</h3>
              <p className="mx-auto mt-1 max-w-xl text-xs text-slate-500 dark:text-slate-400">
                Create a ground-truth dataset under <strong>Datasets &amp; Labeling</strong>, verify queries and assign
                chunk relevance grades (0–3), then click <strong>Run Benchmark</strong> to measure actual retrieval
                quality and latency across Configurations A, B, C, and D.
              </p>
              <button
                type="button"
                onClick={() => setActiveTab("datasets")}
                className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700"
              >
                <Plus className="h-3.5 w-3.5" />
                Prepare Dataset &amp; Labels
              </button>
            </div>
          ) : (
            <>
              {/* Overview Run Metadata & Metric Cards (Section A) */}
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
                  <span>
                    Run <code className="font-mono">{selectedRun.id}</code> · Dataset:{" "}
                    <strong>{selectedRun.dataset_name}</strong> (v{selectedRun.dataset_version}) ·{" "}
                    {new Date(selectedRun.started_at).toLocaleString()}
                  </span>
                  <span>
                    Embedding: <code>{selectedRun.embedding_model}</code> · Reranker:{" "}
                    <code>{selectedRun.reranker_model}</code> · Queries: {selectedRun.eligible_queries} eligible /{" "}
                    {selectedRun.unanswerable_queries} unanswerable
                  </span>
                </div>

                <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                  {activeConfigs.map((cfg) => {
                    const summary = selectedRun.config_summaries[cfg];
                    const kMetrics =
                      categoryFilter === "__all__"
                        ? summary.cutoff_metrics[String(cutoffK)]
                        : summary.category_metrics[categoryFilter]?.[String(cutoffK)];
                    return (
                      <div
                        key={cfg}
                        className="rounded-xl border border-slate-200 p-4 dark:border-slate-800"
                        style={{ borderTopWidth: 4, borderTopColor: CONFIG_META[cfg].color }}
                      >
                        <div className="text-xs font-bold">{CONFIG_META[cfg].fullLabel}</div>
                        <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
                          <div>
                            <span className="text-[11px] text-slate-500">P@{cutoffK}</span>
                            <p className="font-mono font-bold">{(kMetrics?.precision ?? 0).toFixed(3)}</p>
                          </div>
                          <div>
                            <span className="text-[11px] text-slate-500">R@{cutoffK}</span>
                            <p className="font-mono font-bold">{(kMetrics?.recall ?? 0).toFixed(3)}</p>
                          </div>
                          <div>
                            <span className="text-[11px] text-slate-500">F1@{cutoffK}</span>
                            <p className="font-mono font-bold">{(kMetrics?.f1 ?? 0).toFixed(3)}</p>
                          </div>
                          <div>
                            <span className="text-[11px] text-slate-500">MRR@{cutoffK}</span>
                            <p className="font-mono font-bold">{(kMetrics?.mrr ?? 0).toFixed(3)}</p>
                          </div>
                          <div>
                            <span className="text-[11px] text-slate-500">MAP@{cutoffK}</span>
                            <p className="font-mono font-bold">{(kMetrics?.map ?? 0).toFixed(3)}</p>
                          </div>
                          <div>
                            <span className="text-[11px] text-slate-500">nDCG@{cutoffK}</span>
                            <p className="font-mono font-bold">{(kMetrics?.ndcg ?? 0).toFixed(3)}</p>
                          </div>
                        </div>
                        <div className="mt-3 border-t border-slate-100 pt-2 text-[11px] text-slate-600 dark:border-slate-800 dark:text-slate-400">
                          Avg Latency: <strong>{summary.latency.mean_ms.toFixed(2)} ms</strong> · P95:{" "}
                          <strong>{summary.latency.p95_ms.toFixed(2)} ms</strong>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Graphical Visualization Suite (Figures 1 - 6) */}
              <div className="grid gap-5 xl:grid-cols-2">
                <NormalizedGroupedBarFigure
                  figureNumber="Figure 1"
                  title={`Precision@${cutoffK}, Recall@${cutoffK}, and F1@${cutoffK} Comparison`}
                  caption="Comparison of exact cutoff precision, complete-ground-truth recall, and harmonic F1 across retrieval pipelines."
                  filename={`figure-1-prf1-k${cutoffK}.png`}
                  run={selectedRun}
                  cutoffK={cutoffK}
                  categoryFilter={categoryFilter}
                  metrics={[
                    { key: "precision", label: "Precision" },
                    { key: "recall", label: "Recall" },
                    { key: "f1", label: "F1" },
                  ]}
                />

                <NormalizedGroupedBarFigure
                  figureNumber="Figure 2"
                  title={`Ranking Quality Comparison: MRR@${cutoffK}, MAP@${cutoffK}, nDCG@${cutoffK}`}
                  caption="Rank-sensitive retrieval effectiveness comparing first-relevant rank (MRR), average precision (MAP), and graded gain (nDCG)."
                  filename={`figure-2-ranking-k${cutoffK}.png`}
                  run={selectedRun}
                  cutoffK={cutoffK}
                  categoryFilter={categoryFilter}
                  metrics={[
                    { key: "mrr", label: "MRR" },
                    { key: "map", label: "MAP" },
                    { key: "ndcg", label: "nDCG" },
                  ]}
                />

                <LatencyComparisonFigure run={selectedRun} />

                <PrecisionRecallCurvesFigure run={selectedRun} categoryFilter={categoryFilter} />

                <div className="space-y-2">
                  <div className="flex justify-end">
                    <label className="flex items-center gap-2 text-xs">
                      <span className="text-slate-500">Figure 5 Metric:</span>
                      <select
                        value={catChartMetric}
                        onChange={(e) => setCatChartMetric(e.target.value as typeof catChartMetric)}
                        className="rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
                      >
                        <option value="ndcg">nDCG</option>
                        <option value="mrr">MRR</option>
                        <option value="precision">Precision</option>
                        <option value="recall">Recall</option>
                        <option value="f1">F1</option>
                      </select>
                    </label>
                  </div>
                  <CategoryPerformanceFigure run={selectedRun} cutoffK={cutoffK} metricKey={catChartMetric} />
                </div>

                <RelativeImprovementFigure run={selectedRun} cutoffK={cutoffK} />
              </div>

              {/* Query-Level Results Drilldown (Section E) */}
              <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <h3 className="text-sm font-semibold">Query-Level Retrieval Results (K = {cutoffK})</h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                        <th className="py-2 pr-3">ID</th>
                        <th className="py-2 pr-3">Query</th>
                        <th className="py-2 pr-3">Category</th>
                        {activeConfigs.map((cfg) => (
                          <th key={cfg} className="py-2 pr-3">
                            {cfg} (MRR / nDCG / ms)
                          </th>
                        ))}
                        <th className="py-2">Chunks</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {queryCodesOrder.map((qCode) => {
                        const row = queryMetaMap[qCode];
                        if (categoryFilter !== "__all__" && row.category !== categoryFilter) {
                          return null;
                        }
                        return (
                          <tr key={qCode}>
                            <td className="py-2 pr-3 font-mono font-semibold">{qCode}</td>
                            <td className="max-w-xs truncate py-2 pr-3">{row.query_text}</td>
                            <td className="py-2 pr-3">
                              <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] dark:bg-slate-800">
                                {row.category}
                              </span>
                            </td>
                            {activeConfigs.map((cfg) => {
                              const qr = row.results[cfg];
                              const cm = qr?.cutoffs[String(cutoffK)];
                              return (
                                <td key={cfg} className="py-2 pr-3 font-mono text-[11px]">
                                  {qr?.status === "failed" ? (
                                    <span className="text-rose-500">ERR</span>
                                  ) : qr?.is_unanswerable ? (
                                    <span className="text-slate-400">
                                      Unans ({qr.deduplicated_retrieved_count} hits / {qr.latency_ms.toFixed(1)}ms)
                                    </span>
                                  ) : cm ? (
                                    `${cm.reciprocal_rank.toFixed(2)} / ${cm.ndcg.toFixed(2)} / ${qr.latency_ms.toFixed(1)}`
                                  ) : (
                                    "-"
                                  )}
                                </td>
                              );
                            })}
                            <td className="py-2">
                              <button
                                type="button"
                                onClick={() =>
                                  setInspectedQueryCode(inspectedQueryCode === qCode ? null : qCode)
                                }
                                className="rounded border border-slate-300 px-2 py-1 text-[11px] hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                              >
                                {inspectedQueryCode === qCode ? "Hide" : "Inspect"}
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {inspectedQueryCode && queryMetaMap[inspectedQueryCode] && (
                  <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950">
                    <h4 className="text-xs font-bold">
                      Retrieved Chunks &amp; Ground-Truth Labels — {inspectedQueryCode}:{" "}
                      {queryMetaMap[inspectedQueryCode].query_text}
                    </h4>
                    <div className="grid gap-3 md:grid-cols-2">
                      {activeConfigs.map((cfg) => {
                        const qr = queryMetaMap[inspectedQueryCode].results[cfg];
                        if (!qr) return null;
                        return (
                          <div key={cfg} className="rounded border border-slate-200 bg-white p-3 text-xs dark:border-slate-800 dark:bg-slate-900">
                            <div className="mb-2 font-semibold">{CONFIG_META[cfg].shortLabel}</div>
                            {qr.retrieved_hits.length === 0 ? (
                              <p className="text-[11px] text-slate-400">No chunks retrieved.</p>
                            ) : (
                              <ul className="space-y-1.5">
                                {qr.retrieved_hits.slice(0, 5).map((h) => (
                                  <li key={h.chunk_id} className="rounded border border-slate-100 p-2 text-[11px] dark:border-slate-800">
                                    <div className="flex items-center justify-between gap-2">
                                      <span className="font-semibold">
                                        #{h.rank} {h.file_name} (chunk {h.chunk_index})
                                      </span>
                                      <span
                                        className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                                          h.relevance_grade !== null && h.relevance_grade >= 1
                                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                                            : h.relevance_grade === 0
                                              ? "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                                              : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                                        }`}
                                      >
                                        {h.relevance_grade !== null ? `Grade ${h.relevance_grade}` : "Unlabeled"}
                                      </span>
                                    </div>
                                    <p className="mt-1 line-clamp-2 text-slate-600 dark:text-slate-400">{h.excerpt}</p>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>

              {/* Historical Benchmark Comparison (Section F + Figure 7) */}
              <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold">Historical Benchmark Comparison</h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Select two or more benchmark runs to compare retrieval quality and latency over time.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleCompareRuns()}
                    disabled={compareIds.length < 2}
                    className="rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
                  >
                    Compare Selected ({compareIds.length})
                  </button>
                </div>

                <div className="flex flex-wrap gap-2">
                  {runs.map((r) => {
                    const checked = compareIds.includes(r.id);
                    return (
                      <label
                        key={r.id}
                        className={`inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-1.5 text-xs ${
                          checked
                            ? "border-brand-600 bg-brand-600/10"
                            : "border-slate-200 dark:border-slate-800"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setCompareIds((prev) =>
                              prev.includes(r.id) ? prev.filter((x) => x !== r.id) : [...prev, r.id]
                            )
                          }
                        />
                        <span>
                          {r.dataset_name} v{r.dataset_version} ({new Date(r.started_at).toLocaleDateString()})
                        </span>
                      </label>
                    );
                  })}
                </div>

                {compareResult && (
                  <div className="space-y-4">
                    <HistoricalComparisonFigure compare={compareResult} />
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                            <th className="py-2 pr-3">Config</th>
                            <th className="py-2 pr-3">Δ Precision@{compareResult.cutoff_k}</th>
                            <th className="py-2 pr-3">Δ Recall@{compareResult.cutoff_k}</th>
                            <th className="py-2 pr-3">Δ MRR@{compareResult.cutoff_k}</th>
                            <th className="py-2 pr-3">Δ nDCG@{compareResult.cutoff_k}</th>
                            <th className="py-2">Δ Mean Latency (ms)</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                          {compareResult.deltas.map((d) => (
                            <tr key={d.config_code}>
                              <td className="py-2 pr-3 font-semibold">{CONFIG_META[d.config_code].shortLabel}</td>
                              <td className="py-2 pr-3 font-mono">{d.precision_diff >= 0 ? "+" : ""}{d.precision_diff.toFixed(4)}</td>
                              <td className="py-2 pr-3 font-mono">{d.recall_diff >= 0 ? "+" : ""}{d.recall_diff.toFixed(4)}</td>
                              <td className="py-2 pr-3 font-mono">{d.mrr_diff >= 0 ? "+" : ""}{d.mrr_diff.toFixed(4)}</td>
                              <td className="py-2 pr-3 font-mono">{d.ndcg_diff >= 0 ? "+" : ""}{d.ndcg_diff.toFixed(4)}</td>
                              <td className="py-2 font-mono">{d.mean_latency_ms_diff >= 0 ? "+" : ""}{d.mean_latency_ms_diff.toFixed(2)} ms</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      ) : (
        /* Datasets & Graded Chunk Relevance Labeling Tab */
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="space-y-4 lg:col-span-5">
            <form
              onSubmit={(e) => void handleCreateDataset(e)}
              className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
            >
              <h3 className="text-sm font-semibold">Create Evaluation Dataset</h3>
              <input
                type="text"
                required
                value={newDatasetName}
                onChange={(e) => setNewDatasetName(e.target.value)}
                placeholder="Dataset name (e.g., Enterprise QA v1)"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                type="text"
                value={newDatasetDesc}
                onChange={(e) => setNewDatasetDesc(e.target.value)}
                placeholder="Optional description..."
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="submit"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-brand-700"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Create Dataset
                </button>
                <button
                  type="button"
                  onClick={() => setShowImportBox((v) => !v)}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                >
                  Import JSON
                </button>
                {selectedDatasetId && (
                  <button
                    type="button"
                    onClick={() => void handleExportDataset()}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Export JSON
                  </button>
                )}
              </div>

              {showImportBox && (
                <div className="space-y-2 pt-2">
                  <textarea
                    rows={4}
                    value={importJsonText}
                    onChange={(e) => setImportJsonText(e.target.value)}
                    placeholder="Paste dataset export JSON here..."
                    className="w-full rounded-lg border border-slate-300 bg-white p-2 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-950"
                  />
                  <button
                    type="button"
                    onClick={() => void handleImportDataset()}
                    className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white"
                  >
                    Confirm Import
                  </button>
                </div>
              )}
            </form>

            {selectedDatasetId && (
              <form
                onSubmit={(e) => void handleAddQuery(e)}
                className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold">Add Evaluation Query</h3>
                  <button
                    type="button"
                    onClick={() => void handleSuggestQueries()}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-[11px] font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    <Sparkles className="h-3 w-3" />
                    Draft Suggestions
                  </button>
                </div>

                <textarea
                  rows={2}
                  required
                  value={newQueryText}
                  onChange={(e) => setNewQueryText(e.target.value)}
                  placeholder="Enter evaluation query..."
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
                <select
                  value={newQueryCategory}
                  onChange={(e) => setNewQueryCategory(e.target.value as EvalQueryCategory)}
                  aria-label="New Query Category"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                >
                  {CATEGORIES.map((c) => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  value={newQueryNotes}
                  onChange={(e) => setNewQueryNotes(e.target.value)}
                  placeholder="Optional relevance explanation..."
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
                <button
                  type="submit"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-brand-700"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add Query
                </button>
              </form>
            )}

            {suggestions.length > 0 && (
              <div className="space-y-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs">
                <div className="font-bold text-amber-800 dark:text-amber-200">
                  Unverified Question Drafts (Human Verification Required)
                </div>
                {suggestions.map((s) => (
                  <div key={s.query_text} className="rounded border border-amber-500/30 bg-white p-2.5 dark:bg-slate-900">
                    <p className="font-medium">{s.query_text}</p>
                    <p className="mt-0.5 text-[11px] text-slate-500">{s.rationale}</p>
                    <button
                      type="button"
                      onClick={() => void handleAcceptSuggestionAsDraft(s)}
                      className="mt-1.5 rounded bg-amber-600 px-2.5 py-1 text-[11px] font-semibold text-white"
                    >
                      Add as Unverified Draft
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Query List + Candidate Chunk Relevance Grader */}
          <div className="space-y-4 lg:col-span-7">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">
                  Queries ({datasetDetail?.queries.length ?? 0})
                </h3>
                <select
                  value={selectedDatasetId}
                  onChange={(e) => {
                    setSelectedDatasetId(e.target.value);
                    void loadDatasetDetails(e.target.value);
                  }}
                  aria-label="Select Dataset to Edit"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
                >
                  {datasets.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} (v{d.version})
                    </option>
                  ))}
                </select>
              </div>

              {!datasetDetail || datasetDetail.queries.length === 0 ? (
                <p className="py-6 text-center text-xs text-slate-500">
                  Select or create a dataset and add queries (recommended 25–30 across all 5 categories).
                </p>
              ) : (
                <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                  {datasetDetail.queries.map((q) => (
                    <div
                      key={q.id}
                      className={`rounded-lg border p-3 text-xs ${
                        activeLabelQuery?.id === q.id
                          ? "border-brand-600 bg-brand-600/5"
                          : "border-slate-200 dark:border-slate-800"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-bold">{q.query_code}</span>
                          <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] dark:bg-slate-800">
                            {q.category}
                          </span>
                          <span
                            className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                              q.is_verified
                                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                                : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                            }`}
                          >
                            {q.is_verified ? "Verified" : "Needs Verification"}
                          </span>
                          <span className="text-[11px] text-slate-500">
                            {q.relevance_labels.filter((l) => l.relevance_grade >= 1).length} relevant label(s)
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {!q.is_verified && (
                            <button
                              type="button"
                              onClick={() =>
                                void api
                                  .updateEvalQuery(q.dataset_id, q.id, { is_verified: true })
                                  .then(() => loadDatasetDetails(q.dataset_id))
                              }
                              className="rounded bg-emerald-600 px-2 py-1 text-[10px] font-semibold text-white"
                            >
                              Verify
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleSearchCandidates(q)}
                            disabled={q.is_unanswerable}
                            className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-1 text-[11px] hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800"
                          >
                            <Search className="h-3 w-3" />
                            Label Chunks
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              void api
                                .deleteEvalQuery(q.dataset_id, q.id)
                                .then(() => loadDatasetDetails(q.dataset_id))
                            }
                            aria-label={`Delete ${q.query_code}`}
                            className="rounded border border-rose-300 p-1 text-rose-600 hover:bg-rose-50 dark:border-rose-900"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                      <p className="mt-1 font-medium">{q.query_text}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {activeLabelQuery && (
              <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold">
                    Candidate Chunks for {activeLabelQuery.query_code}:{" "}
                    <span className="font-normal text-slate-500">{activeLabelQuery.query_text}</span>
                  </h3>
                  {loadingCandidates && <span className="text-xs text-slate-400">Searching...</span>}
                </div>

                {candidateChunks.length === 0 && !loadingCandidates ? (
                  <p className="py-4 text-xs text-slate-500">
                    Click <strong>Label Chunks</strong> on any answerable query to search and grade retrieved chunks (0–3).
                  </p>
                ) : (
                  <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
                    {candidateChunks.map((chunk) => (
                      <div key={chunk.chunk_id} className="rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold">
                            {chunk.file_name} · Chunk #{chunk.chunk_index}
                            {chunk.page_number ? ` · Page ${chunk.page_number}` : ""}
                          </span>
                          <div className="flex items-center gap-1">
                            {GRADE_OPTIONS.map((g) => (
                              <button
                                key={g.grade}
                                type="button"
                                onClick={() => void handleAssignGrade(chunk, g.grade)}
                                className={`rounded px-2 py-0.5 text-[11px] font-semibold ${
                                  chunk.existing_grade === g.grade
                                    ? "bg-brand-600 text-white"
                                    : "border border-slate-300 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                                }`}
                                title={g.label}
                              >
                                {g.short}: {g.label}
                              </button>
                            ))}
                          </div>
                        </div>
                        <p className="mt-1.5 text-[11px] text-slate-600 dark:text-slate-400">{chunk.excerpt}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
