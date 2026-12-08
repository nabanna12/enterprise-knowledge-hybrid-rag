import { Activity, FileText, FolderKanban, MessageSquare, Play, RefreshCw, Square } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import type { AISettingsResponse, MonitoringStatusResponse } from "../types/api";

export function DashboardPage() {
  const { api, apiToken, health, healthError, refreshHealth, setActivePage } = useApp();
  const [sourcesCount, setSourcesCount] = useState(0);
  const [docsCount, setDocsCount] = useState(0);
  const [conversationsCount, setConversationsCount] = useState(0);
  const [monitoring, setMonitoring] = useState<MonitoringStatusResponse | null>(null);
  const [aiSettings, setAiSettings] = useState<AISettingsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionBanner, setActionBanner] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      await refreshHealth();
      if (!apiToken) return;
      const [sources, docs, convs, mon, cfg] = await Promise.all([
        api.listSources(),
        api.listDocuments({ limit: 1 }),
        api.listConversations(),
        api.getMonitoringStatus(),
        api.getSettings(),
      ]);
      setSourcesCount(sources.length);
      setDocsCount(docs.total);
      setConversationsCount(convs.length);
      setMonitoring(mon);
      setAiSettings(cfg);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard overview.");
    } finally {
      setLoading(false);
    }
  }, [api, apiToken, refreshHealth]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const handleToggleWatcher = async () => {
    setActionBanner(null);
    try {
      const next = monitoring?.running
        ? await api.stopMonitoring()
        : await api.startMonitoring();
      setMonitoring(next);
      setActionBanner(next.running ? "Watchdog file monitor started." : "Watchdog file monitor stopped.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to toggle Watchdog monitor.");
    }
  };

  const handleReconcile = async () => {
    setActionBanner(null);
    try {
      const res = await api.reconcileMonitoring(false);
      setActionBanner(`Reconciliation complete: ${res.sources_reconciled} source(s) checked.`);
      await loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reconciliation failed.");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold">System Dashboard</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Live knowledge index status, local AI provider readiness, and Watchdog sync controls.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadOverview()}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {(error || healthError) && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-600 dark:text-rose-300">
          {error || healthError}
        </div>
      )}

      {actionBanner && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm text-emerald-700 dark:text-emerald-300">
          {actionBanner}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <button
          type="button"
          onClick={() => setActivePage("sources")}
          className="rounded-xl border border-slate-200 bg-white p-5 text-left shadow-sm transition hover:border-brand-500 dark:border-slate-800 dark:bg-slate-900"
        >
          <FolderKanban className="h-5 w-5 text-brand-500" />
          <p className="mt-3 text-2xl font-bold">{sourcesCount}</p>
          <p className="text-xs text-slate-500 dark:text-slate-400">Authorized Folders</p>
        </button>
        <button
          type="button"
          onClick={() => setActivePage("documents")}
          className="rounded-xl border border-slate-200 bg-white p-5 text-left shadow-sm transition hover:border-brand-500 dark:border-slate-800 dark:bg-slate-900"
        >
          <FileText className="h-5 w-5 text-emerald-500" />
          <p className="mt-3 text-2xl font-bold">{docsCount}</p>
          <p className="text-xs text-slate-500 dark:text-slate-400">Indexed Documents</p>
        </button>
        <button
          type="button"
          onClick={() => setActivePage("history")}
          className="rounded-xl border border-slate-200 bg-white p-5 text-left shadow-sm transition hover:border-brand-500 dark:border-slate-800 dark:bg-slate-900"
        >
          <MessageSquare className="h-5 w-5 text-violet-500" />
          <p className="mt-3 text-2xl font-bold">{conversationsCount}</p>
          <p className="text-xs text-slate-500 dark:text-slate-400">Saved Conversations</p>
        </button>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <Activity className="h-5 w-5 text-amber-500" />
          <p className="mt-3 text-2xl font-bold">
            {monitoring?.running ? "Active" : "Stopped"}
          </p>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Watchdog ({monitoring?.watched_count ?? 0} folders)
          </p>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold">Core Services & AI Providers</h3>
          <div className="mt-4 space-y-2.5 text-sm">
            {health &&
              Object.entries(health.components).map(([name, comp]) => (
                <div
                  key={name}
                  className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 dark:border-slate-800"
                >
                  <span className="font-medium capitalize">{name}</span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                      comp.status === "up"
                        ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                        : "bg-rose-500/15 text-rose-600 dark:text-rose-400"
                    }`}
                  >
                    {comp.status.toUpperCase()}
                  </span>
                </div>
              ))}
            {aiSettings && (
              <>
                <div className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 dark:border-slate-800">
                  <span className="font-medium">
                    Ollama ({aiSettings.providers.ollama.model_name})
                  </span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                      aiSettings.providers.ollama.available
                        ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                        : "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                    }`}
                  >
                    {aiSettings.providers.ollama.available ? "READY" : "OFFLINE"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 dark:border-slate-800">
                  <span className="font-medium">
                    OpenAI ({aiSettings.providers.openai.model_name})
                  </span>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                    {aiSettings.cloud_consent_granted ? "CONSENTED" : "LOCAL-ONLY GUARD"}
                  </span>
                </div>
              </>
            )}
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold">Watchdog Monitoring & Reconciliation</h3>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Monitors authorized folders for new, modified, renamed, and deleted files with{" "}
            {monitoring?.debounce_seconds ?? 2}s debouncing.
          </p>
          <div className="mt-4 flex flex-wrap gap-3">
            <button
              type="button"
              disabled={!apiToken}
              onClick={() => void handleToggleWatcher()}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold text-white disabled:opacity-50 ${
                monitoring?.running
                  ? "bg-rose-600 hover:bg-rose-700"
                  : "bg-emerald-600 hover:bg-emerald-700"
              }`}
            >
              {monitoring?.running ? (
                <>
                  <Square className="h-3.5 w-3.5" />
                  Stop Watcher
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5" />
                  Start Watcher
                </>
              )}
            </button>
            <button
              type="button"
              disabled={!apiToken}
              onClick={() => void handleReconcile()}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Reconcile All Now
            </button>
          </div>
          {monitoring && (
            <div className="mt-4 grid grid-cols-2 gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60">
              <div>
                <p className="text-slate-500">Pending Events</p>
                <p className="mt-0.5 font-semibold">{monitoring.pending_events}</p>
              </div>
              <div>
                <p className="text-slate-500">Dispatched Events</p>
                <p className="mt-0.5 font-semibold">{monitoring.events_dispatched}</p>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
