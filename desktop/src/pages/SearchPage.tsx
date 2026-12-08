import { Eye, Search as SearchIcon, SlidersHorizontal } from "lucide-react";
import { useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import type { KnowledgeSource, SearchMode, SearchResponse } from "../types/api";

export function SearchPage() {
  const { api, openDocumentPreview } = useApp();
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [useReranker, setUseReranker] = useState(true);
  const [sourceId, setSourceId] = useState("");
  const [extension, setExtension] = useState("");
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listSources().then(setSources).catch(() => undefined);
  }, [api]);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.search({
        query: query.trim(),
        mode,
        top_k: 10,
        use_reranker: mode === "hybrid" ? useReranker : false,
        filters: {
          source_ids: sourceId ? [sourceId] : undefined,
          file_extensions: extension ? [extension] : undefined,
        },
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold">Hybrid Knowledge Search</h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          PostgreSQL Full-Text Search + pgvector semantic similarity + RRF + local Cross-Encoder reranking.
        </p>
      </div>

      <form
        onSubmit={(e) => void handleSearch(e)}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1">
            <SearchIcon className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              required
              placeholder="Search exact codes, concepts, or policy clauses..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="rounded-lg bg-brand-600 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
          >
            {loading ? "Searching..." : "Search"}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span className="inline-flex items-center gap-1 text-slate-500">
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Mode:
          </span>
          {(["hybrid", "keyword", "semantic"] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMode(m)}
              className={`rounded-lg px-3 py-1.5 font-semibold capitalize ${
                mode === m
                  ? "bg-brand-600 text-white"
                  : "border border-slate-300 dark:border-slate-700"
              }`}
            >
              {m}
            </button>
          ))}

          <select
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

          {mode === "hybrid" && (
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={useReranker}
                onChange={(e) => setUseReranker(e.target.checked)}
              />
              Cross-Encoder Rerank
            </label>
          )}
        </div>
      </form>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-600 dark:text-rose-300">
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>
              Found <strong>{result.total_results}</strong> results in{" "}
              <strong>{result.latency_ms} ms</strong> ({result.mode}
              {result.reranked ? " + reranked" : ""})
            </span>
            <span>
              Candidates: keyword {result.keyword_candidates} / semantic {result.semantic_candidates}
            </span>
          </div>

          {result.results.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-700">
              No matching chunks found for this query and filter combination.
            </div>
          ) : (
            result.results.map((item) => (
              <article
                key={item.chunk_id}
                className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold">{item.file_name}</h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {item.page_number !== null ? `Page ${item.page_number}` : "Page N/A"}
                      {item.section_heading ? ` · ${item.section_heading}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                      score {item.final_score.toFixed(3)}
                    </span>
                    <button
                      type="button"
                      onClick={() => openDocumentPreview(item.document_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      Preview
                    </button>
                  </div>
                </div>
                <p className="mt-3 text-sm leading-relaxed text-slate-700 dark:text-slate-300">
                  {item.excerpt}
                </p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {item.matched_by.map((src) => (
                    <span
                      key={src}
                      className="rounded-full bg-brand-500/15 px-2 py-0.5 text-[11px] font-medium text-brand-600 dark:text-brand-400"
                    >
                      {src}
                    </span>
                  ))}
                </div>
              </article>
            ))
          )}
        </div>
      )}
    </div>
  );
}
