import { FolderPlus, Pause, Play, RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import { pickAuthorizedFolder } from "../services/tauriBridge";
import type { KnowledgeSource } from "../types/api";

export function SourcesPage() {
  const { api } = useApp();
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [folderPath, setFolderPath] = useState("");
  const [sourceName, setSourceName] = useState("");
  const [autoSync, setAutoSync] = useState(true);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const loadSources = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setSources(await api.listSources());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load authorized sources.");
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => {
    void loadSources();
  }, [loadSources]);

  const handleBrowseFolder = async () => {
    setError(null);
    try {
      const picked = await pickAuthorizedFolder();
      if (picked) {
        setFolderPath(picked);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Folder picker unavailable.");
    }
  };

  const handleAuthorize = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!folderPath.trim()) return;
    setError(null);
    setMessage(null);
    try {
      const created = await api.createSource({
        folder_path: folderPath.trim(),
        name: sourceName.trim() || undefined,
        auto_sync: autoSync,
      });
      setFolderPath("");
      setSourceName("");
      setMessage(`Authorized folder "${created.name}". Click Scan Now to index its files.`);
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not authorize folder.");
    }
  };

  const handleScan = async (id: string) => {
    setBusyId(id);
    setError(null);
    setMessage(null);
    try {
      const job = await api.scanSource(id, false);
      setMessage(`Scan ${job.status}: ${JSON.stringify(job.result_summary)}`);
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scan failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handlePauseResume = async (src: KnowledgeSource) => {
    setBusyId(src.id);
    setError(null);
    try {
      if (src.is_paused) {
        await api.resumeSource(src.id);
      } else {
        await api.pauseSource(src.id);
      }
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update pause state.");
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (src: KnowledgeSource) => {
    setBusyId(src.id);
    setError(null);
    try {
      await api.deleteSource(src.id);
      setMessage(`Removed "${src.name}" from index (original files on disk untouched).`);
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove source.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold">Authorized Knowledge Sources</h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Explicitly authorize local folders to index read-only. Files outside authorized folders are blocked.
        </p>
      </div>

      <form
        onSubmit={(e) => void handleAuthorize(e)}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="grid gap-4 md:grid-cols-3">
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 md:col-span-2">
            Absolute Folder Path
            <div className="mt-1.5 flex gap-2">
              <input
                type="text"
                required
                placeholder="C:\Users\Admin\Documents\Knowledge"
                value={folderPath}
                onChange={(e) => setFolderPath(e.target.value)}
                className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <button
                type="button"
                onClick={() => void handleBrowseFolder()}
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                Browse...
              </button>
            </div>
          </label>
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            Display Name (Optional)
            <input
              type="text"
              placeholder="HR & Security Policies"
              value={sourceName}
              onChange={(e) => setSourceName(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-600 dark:text-slate-300">
            <input
              type="checkbox"
              checked={autoSync}
              onChange={(e) => setAutoSync(e.target.checked)}
              className="rounded border-slate-300"
            />
            Enable automatic Watchdog incremental sync
          </label>
          <button
            type="submit"
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700"
          >
            <FolderPlus className="h-4 w-4" />
            Authorize Folder
          </button>
        </div>
      </form>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-600 dark:text-rose-300">
          {error}
        </div>
      )}
      {message && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-300">
          {message}
        </div>
      )}

      <div className="space-y-3">
        {loading && sources.length === 0 ? (
          <p className="text-sm text-slate-500">Loading authorized folders...</p>
        ) : sources.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-700">
            No authorized folders yet. Add a local folder above to start indexing.
          </div>
        ) : (
          sources.map((src) => (
            <div
              key={src.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <h3 className="font-semibold">{src.name}</h3>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      src.is_paused
                        ? "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                        : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                    }`}
                  >
                    {src.is_paused ? "paused" : src.status}
                  </span>
                </div>
                <p className="mt-1 truncate text-xs text-slate-500 dark:text-slate-400">
                  {src.folder_path}
                </p>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  Documents: <strong>{src.document_count}</strong> · Auto-sync:{" "}
                  <strong>{src.auto_sync ? "On" : "Off"}</strong>
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={busyId === src.id || src.is_paused}
                  onClick={() => void handleScan(src.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${busyId === src.id ? "animate-spin" : ""}`} />
                  Scan Now
                </button>
                <button
                  type="button"
                  disabled={busyId === src.id}
                  onClick={() => void handlePauseResume(src)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                >
                  {src.is_paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
                  {src.is_paused ? "Resume" : "Pause"}
                </button>
                <button
                  type="button"
                  disabled={busyId === src.id}
                  onClick={() => void handleDelete(src)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-1.5 text-xs font-semibold text-rose-600 hover:bg-rose-500/10 dark:text-rose-400"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Remove
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
