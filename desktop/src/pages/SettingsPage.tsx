import {
  Activity,
  Cpu,
  RefreshCw,
  Save,
  Server,
  Shield,
  ShieldAlert,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import { getDeviceCapabilities } from "../services/tauriBridge";
import type {
  AIMode,
  AISettingsResponse,
  InferenceDiagnosticsResponse,
  InferenceMode,
  NativeDeviceCapabilities,
} from "../types/api";

function toCanonicalMode(mode?: string | null): InferenceMode {
  if (mode === "local" || mode === "local_only") return "local";
  if (mode === "server" || mode === "cloud_only") return "server";
  return "auto";
}

export function SettingsPage() {
  const { api, apiBaseUrl, apiToken, setConnectionConfig, refreshHealth } = useApp();
  const [urlInput, setUrlInput] = useState(apiBaseUrl);
  const [tokenInput, setTokenInput] = useState(apiToken);

  const [aiSettings, setAiSettings] = useState<AISettingsResponse | null>(null);
  const [diagnostics, setDiagnostics] = useState<InferenceDiagnosticsResponse | null>(null);
  const [nativeCaps, setNativeCaps] = useState<NativeDeviceCapabilities | null>(null);
  const [aiMode, setAiMode] = useState<InferenceMode>("local");
  const [localModel, setLocalModel] = useState("llama3.2:latest");
  const [cloudModel, setCloudModel] = useState("gpt-4o-mini");
  const [cloudConsent, setCloudConsent] = useState(false);
  const [chunkSize, setChunkSize] = useState(600);
  const [chunkOverlap, setChunkOverlap] = useState(90);

  const [saving, setSaving] = useState(false);
  const [refreshingDiag, setRefreshingDiag] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadSettings = useCallback(async () => {
    setNativeCaps(await getDeviceCapabilities().catch(() => null));
    if (!apiToken) return;
    setError(null);
    try {
      const [cfg, diag] = await Promise.all([
        api.getSettings(),
        api.getDiagnostics().catch(() => null),
      ]);
      setAiSettings(cfg);
      setDiagnostics(diag);
      setAiMode(toCanonicalMode(cfg.ai_mode));
      setLocalModel(cfg.local_llm_model);
      setCloudModel(cfg.cloud_llm_model);
      setCloudConsent(cfg.cloud_consent_granted);
      setChunkSize(cfg.chunk_size_tokens);
      setChunkOverlap(cfg.chunk_overlap_tokens);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load backend AI settings.");
    }
  }, [api, apiToken]);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const handleRefreshDiagnostics = async () => {
    if (!apiToken) return;
    setRefreshingDiag(true);
    try {
      const [cfg, diag, caps] = await Promise.all([
        api.getSettings(),
        api.getDiagnostics(),
        getDeviceCapabilities().catch(() => null),
      ]);
      setAiSettings(cfg);
      setDiagnostics(diag);
      setNativeCaps(caps);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to refresh diagnostics.");
    } finally {
      setRefreshingDiag(false);
    }
  };

  const handleSaveConnection = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);
    setError(null);
    setConnectionConfig(urlInput, tokenInput);
    await refreshHealth();
    setNotice("Local API connection updated.");
  };

  const handleSaveAISettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateSettings({
        ai_mode: aiMode as AIMode,
        local_llm_model: localModel,
        cloud_llm_model: cloudModel,
        cloud_consent_granted: cloudConsent,
        chunk_size_tokens: chunkSize,
        chunk_overlap_tokens: chunkOverlap,
      });
      setAiSettings(updated);
      const diag = await api.getDiagnostics().catch(() => null);
      setDiagnostics(diag);
      await refreshHealth();
      setNotice("AI inference mode, privacy consent, and chunking settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save AI settings.");
    } finally {
      setSaving(false);
    }
  };

  const ollamaHealth = diagnostics?.providers.local || aiSettings?.providers.ollama;
  const serverHealth =
    diagnostics?.providers.server ||
    aiSettings?.providers.remote_server ||
    aiSettings?.providers.openai;

  const activeProviderDisplay = (() => {
    if (aiMode === "local") return "Local Ollama";
    if (aiMode === "server") return "Remote Server AI";
    if (ollamaHealth?.available && (diagnostics?.capabilities.local_suitable ?? true)) {
      return "Automatic (Local Ollama)";
    }
    if (cloudConsent && serverHealth?.available) {
      return "Automatic (Remote Server Fallback)";
    }
    return "Automatic (Checking Availability)";
  })();

  const privacyLabel =
    aiMode === "local" || !cloudConsent
      ? "Local Processing Only"
      : "Remote Processing Permitted";

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h2 className="text-2xl font-bold">Settings &amp; Privacy Controls</h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Choose Local, Server, or Automatic inference, manage remote consent, and inspect local device capabilities.
        </p>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-600 dark:text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm text-emerald-700 dark:text-emerald-300">
          {notice}
        </div>
      )}

      {/* AI Processing Mode & Live Provider Status Card */}
      <form
        onSubmit={(e) => void handleSaveAISettings(e)}
        className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold">AI Processing Mode</h3>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
              privacyLabel === "Local Processing Only"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
            }`}
          >
            <Shield className="h-3.5 w-3.5" />
            Privacy: {privacyLabel}
          </span>
        </div>

        <div className="grid gap-3 sm:grid-cols-3" role="radiogroup" aria-label="AI Processing Mode">
          {[
            {
              id: "local" as const,
              title: "Local AI",
              desc: "Always run locally on Ollama. Prompts never leave this device.",
            },
            {
              id: "server" as const,
              title: "Server AI",
              desc: "Use authenticated remote HTTPS inference server (consent required).",
            },
            {
              id: "auto" as const,
              title: "Automatic",
              desc: "Prefer suitable local Ollama; use remote only if permitted.",
            },
          ].map((opt) => {
            const selected = aiMode === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => setAiMode(opt.id)}
                className={`rounded-xl border p-3.5 text-left transition ${
                  selected
                    ? "border-brand-600 bg-brand-600/10 ring-1 ring-brand-600"
                    : "border-slate-200 hover:border-slate-300 dark:border-slate-800 dark:hover:border-slate-700"
                }`}
              >
                <div className="text-xs font-semibold">{opt.title}</div>
                <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">{opt.desc}</p>
              </button>
            );
          })}
        </div>

        <div className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs dark:border-slate-800 dark:bg-slate-950/60 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <span className="text-slate-500 dark:text-slate-400">Current Provider</span>
            <p className="mt-0.5 font-semibold">{activeProviderDisplay}</p>
          </div>
          <div>
            <span className="text-slate-500 dark:text-slate-400">Configured Model</span>
            <p className="mt-0.5 font-semibold">{localModel}</p>
          </div>
          <div>
            <span className="text-slate-500 dark:text-slate-400">Local Ollama Status</span>
            <p
              className={`mt-0.5 font-semibold ${
                ollamaHealth?.available ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
              }`}
            >
              {ollamaHealth?.available ? "Available" : "Unavailable"}
            </p>
          </div>
          <div>
            <span className="text-slate-500 dark:text-slate-400">Server Status</span>
            <p
              className={`mt-0.5 font-semibold ${
                serverHealth?.available ? "text-emerald-600 dark:text-emerald-400" : "text-slate-600 dark:text-slate-300"
              }`}
            >
              {serverHealth?.available ? "Connected" : "Not Connected"}
            </p>
          </div>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            Local Ollama Model
            <input
              type="text"
              value={localModel}
              onChange={(e) => setLocalModel(e.target.value)}
              list="ollama-models-list"
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
            <datalist id="ollama-models-list">
              {(aiSettings?.providers.ollama_models || []).map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </label>

          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            Remote / Cloud Model
            <input
              type="text"
              value={cloudModel}
              onChange={(e) => setCloudModel(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
        </div>

        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4">
          <label className="flex items-start gap-3 text-xs">
            <input
              type="checkbox"
              checked={cloudConsent}
              onChange={(e) => setCloudConsent(e.target.checked)}
              className="mt-0.5"
            />
            <div>
              <span className="flex items-center gap-1.5 font-semibold text-amber-700 dark:text-amber-300">
                <ShieldAlert className="h-4 w-4" />
                Allow Remote Server Processing (Explicit Permission)
              </span>
              <p className="mt-1 text-slate-600 dark:text-slate-300">
                Disabled by default so sensitive documents remain strictly local. Enabling allows
                queries in Server or Automatic fallback mode to use the authenticated HTTPS remote
                endpoint. Backend remote server configured:{" "}
                <strong>{aiSettings?.remote_server_configured ? "Yes" : "No"}</strong> · HTTPS enforced:{" "}
                <strong>{aiSettings?.remote_https_enforced === false ? "No" : "Yes"}</strong>.
              </p>
            </div>
          </label>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            Chunk Size (Tokens)
            <input
              type="number"
              min={100}
              max={2000}
              value={chunkSize}
              onChange={(e) => setChunkSize(Number(e.target.value))}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            Chunk Overlap (Tokens)
            <input
              type="number"
              min={0}
              max={500}
              value={chunkOverlap}
              onChange={(e) => setChunkOverlap(Number(e.target.value))}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
        </div>

        <button
          type="submit"
          disabled={saving || !apiToken}
          className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-5 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
        >
          <Save className="h-3.5 w-3.5" />
          {saving ? "Saving..." : "Save AI & Privacy Settings"}
        </button>
      </form>

      {/* Capabilities & Non-Sensitive Inference Diagnostics */}
      <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Activity className="h-4 w-4 text-brand-500" />
            Device Capabilities &amp; Inference Diagnostics
          </h3>
          <button
            type="button"
            onClick={() => void handleRefreshDiagnostics()}
            disabled={refreshingDiag || !apiToken}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshingDiag ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>

        <div className="grid gap-3 text-xs sm:grid-cols-3">
          <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
            <div className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-200">
              <Cpu className="h-3.5 w-3.5" />
              Hardware Profile
            </div>
            <p className="mt-1.5 text-slate-600 dark:text-slate-400">
              CPU: {diagnostics?.capabilities.cpu_cores ?? nativeCaps?.cpuCores ?? "-"} cores (
              {diagnostics?.capabilities.acceleration_backend ?? "cpu"})
            </p>
            <p className="text-slate-600 dark:text-slate-400">
              RAM:{" "}
              {diagnostics?.capabilities.available_ram_gb ?? nativeCaps?.availableRamGb ?? "-"} GB
              free /{" "}
              {diagnostics?.capabilities.total_ram_gb ?? nativeCaps?.totalRamGb ?? "-"} GB total
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Local Suitability:{" "}
              <strong>
                {diagnostics?.capabilities.local_suitable ? "Suitable" : "Constrained / Unavailable"}
              </strong>
            </p>
          </div>

          <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
            <div className="flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-200">
              <Server className="h-3.5 w-3.5" />
              Provider Health &amp; Breakers
            </div>
            <p className="mt-1.5 text-slate-600 dark:text-slate-400">
              Local Breaker:{" "}
              <strong>{diagnostics?.circuit_breaker.local?.state ?? "closed"}</strong>
            </p>
            <p className="text-slate-600 dark:text-slate-400">
              Server Breaker:{" "}
              <strong>{diagnostics?.circuit_breaker.server?.state ?? "closed"}</strong>
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Suggested compact model:{" "}
              <code>{diagnostics?.capabilities.recommended_model ?? "llama3.2:latest"}</code>
            </p>
          </div>

          <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
            <div className="font-semibold text-slate-700 dark:text-slate-200">
              Operational Metrics
            </div>
            <p className="mt-1.5 text-slate-600 dark:text-slate-400">
              Requests: <strong>{diagnostics?.telemetry.total_requests ?? 0}</strong> · Fallbacks:{" "}
              <strong>{diagnostics?.telemetry.fallback_count ?? 0}</strong>
            </p>
            <p className="text-slate-600 dark:text-slate-400">
              Avg Retrieval / Rerank:{" "}
              {diagnostics?.telemetry.averages.retrieval_ms ?? 0} /{" "}
              {diagnostics?.telemetry.averages.rerank_ms ?? 0} ms
            </p>
            <p className="text-slate-600 dark:text-slate-400">
              Avg Gen: {diagnostics?.telemetry.averages.generation_ms ?? 0} ms (
              {diagnostics?.telemetry.averages.tokens_per_second ?? 0} tok/s)
            </p>
          </div>
        </div>

        {diagnostics?.capabilities.suitability_reason && (
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Capability note: {diagnostics.capabilities.suitability_reason}
          </p>
        )}
      </div>

      <form
        onSubmit={(e) => void handleSaveConnection(e)}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <h3 className="text-sm font-semibold">Localhost Backend Connection</h3>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            API Base URL
            <input
              type="url"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            LOCAL_API_AUTH_TOKEN
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
        </div>
        <button
          type="submit"
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <Save className="h-3.5 w-3.5" />
          Save Connection
        </button>
      </form>
    </div>
  );
}
