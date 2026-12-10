import {
  Activity,
  CheckCircle2,
  Cloud,
  Cpu,
  Eye,
  EyeOff,
  KeyRound,
  RefreshCw,
  Save,
  Server,
  Shield,
  ShieldAlert,
  Trash2,
  Wifi,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import { getDeviceCapabilities } from "../services/tauriBridge";
import type {
  AIMode,
  AISettingsResponse,
  CloudModelInfo,
  InferenceDiagnosticsResponse,
  InferenceMode,
  NativeDeviceCapabilities,
} from "../types/api";

function toCanonicalMode(mode?: string | null): InferenceMode {
  if (mode === "local" || mode === "local_only") return "local";
  if (mode === "cloud" || mode === "cloud_only") return "cloud";
  if (mode === "server") return "server";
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
  const [cloudProvider, setCloudProvider] = useState<"groq" | "remote" | "openai">("groq");
  const [localModel, setLocalModel] = useState("llama3.2:latest");
  const [groqBaseUrl, setGroqBaseUrl] = useState("https://api.groq.com/openai/v1");
  const [groqModel, setGroqModel] = useState("openai/gpt-oss-20b");
  const [cloudConsent, setCloudConsent] = useState(false);
  const [chunkSize, setChunkSize] = useState(600);
  const [chunkOverlap, setChunkOverlap] = useState(90);

  // Groq key workflow state (key is cleared immediately after save and never restored from backend)
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showApiKey, setShowApiKey] = useState(false);
  const [groqKeyConfigured, setGroqKeyConfigured] = useState(false);
  const [fetchedModels, setFetchedModels] = useState<CloudModelInfo[]>([]);
  const [localTestNotice, setLocalTestNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const [cloudTestNotice, setCloudTestNotice] = useState<{
    ok: boolean;
    text: string;
    testedAt?: string;
  } | null>(null);

  const [saving, setSaving] = useState(false);
  const [savingKey, setSavingKey] = useState(false);
  const [testingLocal, setTestingLocal] = useState(false);
  const [testingCloud, setTestingCloud] = useState(false);
  const [loadingModels, setLoadingModels] = useState(false);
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
      setCloudProvider(cfg.cloud_provider || "groq");
      setLocalModel(cfg.local_llm_model);
      setGroqBaseUrl(cfg.groq_base_url || "https://api.groq.com/openai/v1");
      setGroqModel(cfg.groq_model || cfg.cloud_llm_model || "openai/gpt-oss-20b");
      if (cfg.available_groq_models && cfg.available_groq_models.length > 0) {
        setFetchedModels((prev) =>
          prev.length > 0
            ? prev
            : cfg.available_groq_models!.map((id) => ({
                id,
                owned_by: null,
                context_window: null,
              }))
        );
      }
      setGroqKeyConfigured(Boolean(cfg.groq_key_configured));
      setCloudConsent(cfg.cloud_consent_granted);
      setChunkSize(cfg.chunk_size_tokens);
      setChunkOverlap(cfg.chunk_overlap_tokens);
      if (cfg.last_cloud_test && cfg.last_cloud_test.detail) {
        setCloudTestNotice({
          ok: Boolean(cfg.last_cloud_test.ok),
          text: cfg.last_cloud_test.detail,
          testedAt: cfg.last_cloud_test.tested_at || undefined,
        });
      }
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

  const handleSaveApiKey = async () => {
    const cleaned = apiKeyInput.trim();
    if (!cleaned) {
      setError("Enter a valid Groq API key before saving.");
      return;
    }
    setSavingKey(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.saveGroqApiKey(cleaned);
      setApiKeyInput("");
      setShowApiKey(false);
      setGroqKeyConfigured(res.configured);
      setNotice(res.detail);
      await loadSettings();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to store Groq API key.");
    } finally {
      setSavingKey(false);
    }
  };

  const handleRemoveApiKey = async () => {
    setSavingKey(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.removeGroqApiKey();
      setApiKeyInput("");
      setGroqKeyConfigured(res.configured);
      setCloudTestNotice(null);
      setNotice(res.detail);
      await loadSettings();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove Groq API key.");
    } finally {
      setSavingKey(false);
    }
  };

  const handleTestLocal = async () => {
    setTestingLocal(true);
    setError(null);
    try {
      const res = await api.testOllamaConnection();
      setLocalTestNotice({ ok: res.ok, text: res.detail });
      await loadSettings();
    } catch (err) {
      setLocalTestNotice({
        ok: false,
        text: err instanceof Error ? err.message : "Local Ollama test failed.",
      });
    } finally {
      setTestingLocal(false);
    }
  };

  const handleTestCloud = async () => {
    setTestingCloud(true);
    setError(null);
    try {
      const res = await api.testGroqConnection();
      setCloudTestNotice({
        ok: res.ok,
        text: res.detail,
        testedAt: res.tested_at,
      });
      await loadSettings();
    } catch (err) {
      setCloudTestNotice({
        ok: false,
        text: err instanceof Error ? err.message : "Groq connection test failed.",
      });
    } finally {
      setTestingCloud(false);
    }
  };

  const handleFetchModels = async () => {
    setLoadingModels(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.fetchGroqModels();
      setFetchedModels(res.models);
      if (res.models.length > 0 && !res.models.some((m) => m.id === groqModel)) {
        const preferred =
          res.models.find((m) => m.id === "openai/gpt-oss-20b") || res.models[0];
        setGroqModel(preferred.id);
      }
      setNotice(`Loaded ${res.models.length} models from Groq.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch Groq models.");
    } finally {
      setLoadingModels(false);
    }
  };

  const handleReconcileGroqModel = async () => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const reconciled = await api.reconcileGroqModel();
      setAiSettings(reconciled);
      setGroqModel(reconciled.groq_model || reconciled.cloud_llm_model);
      if (reconciled.last_cloud_test) {
        setCloudTestNotice({
          ok: Boolean(reconciled.last_cloud_test.ok),
          text: reconciled.last_cloud_test.detail || "",
          testedAt: reconciled.last_cloud_test.tested_at || undefined,
        });
      }
      await loadSettings();
      await refreshHealth();
      setNotice(`Updated Groq model to verified model '${reconciled.groq_model || reconciled.cloud_llm_model}'.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch Groq model.");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveAISettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateSettings({
        ai_mode: aiMode as AIMode,
        cloud_provider: cloudProvider,
        local_llm_model: localModel,
        groq_base_url: groqBaseUrl,
        groq_model: groqModel,
        cloud_llm_model: groqModel,
        groq_enabled: cloudConsent && groqKeyConfigured,
        cloud_consent_granted: cloudConsent,
        chunk_size_tokens: chunkSize,
        chunk_overlap_tokens: chunkOverlap,
      });
      setAiSettings(updated);
      setGroqModel(updated.groq_model || updated.cloud_llm_model);
      await loadSettings();
      await refreshHealth();
      setNotice("AI provider routing, model, privacy consent, and chunking settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save AI settings.");
    } finally {
      setSaving(false);
    }
  };

  const ollamaHealth = diagnostics?.providers.local || aiSettings?.providers.ollama;
  const groqHealth = aiSettings?.providers.groq;
  const installedOllamaModels = aiSettings?.providers.ollama_models || [];
  const ollamaModelReady = installedOllamaModels.some(
    (m) => m === localModel || m.startsWith(`${localModel}:`)
  );

  const selectedModelMeta = fetchedModels.find((m) => m.id === groqModel);
  const selectedModelInFetched =
    fetchedModels.length > 0 ? fetchedModels.some((m) => m.id === groqModel) : null;
  const savedModelUnavailable =
    Boolean(aiSettings?.groq_model_retired) ||
    aiSettings?.groq_model_available === false ||
    (selectedModelInFetched === false && groqModel === (aiSettings?.groq_model || aiSettings?.cloud_llm_model));

  const modelOptions: CloudModelInfo[] =
    fetchedModels.length > 0
      ? [
          ...(fetchedModels.some((m) => m.id === groqModel)
            ? []
            : [{ id: groqModel, owned_by: "Unavailable / Retired", context_window: null }]),
          ...fetchedModels,
        ]
      : [
          {
            id: groqModel,
            owned_by: aiSettings?.groq_model_retired ? "Retired" : "Groq",
            context_window: null,
          },
          ...(groqModel !== "openai/gpt-oss-20b"
            ? [{ id: "openai/gpt-oss-20b", owned_by: "OpenAI", context_window: 131072 }]
            : []),
        ];

  const cloudActive = aiMode !== "local" && cloudConsent;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h2 className="text-2xl font-bold">Settings &amp; Privacy Controls</h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Configure Local Ollama, Groq Cloud API (stored securely in Windows Credential Manager), and Automatic routing.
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

      <form
        onSubmit={(e) => void handleSaveAISettings(e)}
        className="space-y-6 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        {/* AI PROVIDER MODE */}
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              AI Provider
            </h3>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
                cloudActive
                  ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                  : "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
              }`}
            >
              <Shield className="h-3.5 w-3.5" />
              {cloudActive
                ? "Privacy: Cloud Inference Active When Routed"
                : "Privacy: Local Processing Only"}
            </span>
          </div>

          <div
            className="grid gap-3 sm:grid-cols-3"
            role="radiogroup"
            aria-label="AI Provider Mode"
          >
            {[
              {
                id: "auto" as const,
                title: "Automatic (Recommended)",
                desc: "Prefer suitable local Ollama; switch to Groq before streaming only if consent enabled.",
              },
              {
                id: "local" as const,
                title: "Local AI",
                desc: "Ollama only. Prompts and excerpts never leave this PC.",
              },
              {
                id: "cloud" as const,
                title: "Cloud AI",
                desc: "Groq Cloud API only (requires saved API key & explicit consent).",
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
        </div>

        {/* LOCAL AI SECTION */}
        <div className="space-y-3 rounded-xl border border-slate-200 p-4 dark:border-slate-800">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              <Cpu className="h-4 w-4 text-brand-500" />
              Local AI (Ollama)
            </h4>
            <button
              type="button"
              onClick={() => void handleTestLocal()}
              disabled={testingLocal || !apiToken}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              <Wifi className="h-3.5 w-3.5" />
              {testingLocal ? "Testing..." : "Test Local Connection"}
            </button>
          </div>

          <div className="grid gap-3 text-xs sm:grid-cols-3">
            <div>
              <span className="text-slate-500 dark:text-slate-400">Ollama Status</span>
              <p
                className={`mt-0.5 font-semibold ${
                  ollamaHealth?.available
                    ? "text-emerald-600 dark:text-emerald-400"
                    : "text-rose-600 dark:text-rose-400"
                }`}
              >
                {ollamaHealth?.available ? "Available" : "Unavailable"}
              </p>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400">Model Availability</span>
              <p className="mt-0.5 font-semibold">
                {ollamaModelReady ? "Installed" : ollamaHealth?.available ? "Check Tag" : "Unknown"}
              </p>
            </div>
            <div>
              <span className="text-slate-500 dark:text-slate-400">Installed Models</span>
              <p className="mt-0.5 font-semibold">{installedOllamaModels.length} local model(s)</p>
            </div>
          </div>

          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            Local Ollama Model (recommended for 8 GB RAM: llama3.2:latest)
            <input
              type="text"
              value={localModel}
              onChange={(e) => setLocalModel(e.target.value)}
              list="ollama-models-list"
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
            <datalist id="ollama-models-list">
              {installedOllamaModels.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </label>

          {localTestNotice && (
            <p
              className={`text-xs ${
                localTestNotice.ok
                  ? "text-emerald-600 dark:text-emerald-400"
                  : "text-rose-600 dark:text-rose-400"
              }`}
            >
              {localTestNotice.text}
            </p>
          )}
        </div>

        {/* CLOUD AI (GROQ) SECTION */}
        <div className="space-y-4 rounded-xl border border-slate-200 p-4 dark:border-slate-800">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              <Cloud className="h-4 w-4 text-brand-500" />
              Cloud AI
            </h4>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-semibold ${
                  groqKeyConfigured
                    ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                    : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                }`}
              >
                <KeyRound className="h-3 w-3" />
                {groqKeyConfigured ? "API Key: Configured" : "API Key: Not Configured"}
              </span>
              <span className="text-slate-500 dark:text-slate-400">
                Store:{" "}
                <strong>
                  {aiSettings?.secret_storage?.available
                    ? aiSettings.secret_storage.backend_name
                    : "Unavailable"}
                </strong>
              </span>
            </div>
          </div>

          {aiSettings?.secret_storage && !aiSettings.secret_storage.available && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-600 dark:text-rose-300">
              {aiSettings.secret_storage.detail}
            </div>
          )}

          <div className="grid gap-4 md:grid-cols-2">
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Cloud Provider
              <select
                value={cloudProvider}
                onChange={(e) =>
                  setCloudProvider(e.target.value as "groq" | "remote" | "openai")
                }
                aria-label="Cloud Provider"
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="groq">Groq Cloud API (Free Tier Supported)</option>
                <option value="remote">Remote FastAPI Server</option>
                <option value="openai">OpenAI Compatible</option>
              </select>
            </label>

            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Groq API Base URL
              <input
                type="url"
                value={groqBaseUrl}
                onChange={(e) => setGroqBaseUrl(e.target.value)}
                placeholder="https://api.groq.com/openai/v1"
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
              />
            </label>
          </div>

          {/* API Key Input & Credential Manager Actions */}
          <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Groq API Key (saved directly to Windows Credential Manager; never returned to UI)
              <div className="mt-1.5 flex flex-wrap gap-2">
                <div className="relative flex-1">
                  <input
                    type={showApiKey ? "text" : "password"}
                    value={apiKeyInput}
                    onChange={(e) => setApiKeyInput(e.target.value)}
                    placeholder={
                      groqKeyConfigured
                        ? "Saved securely — paste new key only to replace"
                        : "Enter gsk_... key from console.groq.com"
                    }
                    aria-label="Groq API Key"
                    autoComplete="off"
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 pr-10 text-sm dark:border-slate-700 dark:bg-slate-900"
                  />
                  <button
                    type="button"
                    onClick={() => setShowApiKey((v) => !v)}
                    aria-label={showApiKey ? "Hide API key" : "Show API key"}
                    className="absolute right-2.5 top-2.5 text-slate-500 hover:text-slate-700 dark:hover:text-slate-200"
                  >
                    {showApiKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>

                <button
                  type="button"
                  onClick={() => void handleSaveApiKey()}
                  disabled={savingKey || !apiToken || !apiKeyInput.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  {savingKey ? "Saving..." : "Save API Key"}
                </button>

                <button
                  type="button"
                  onClick={() => void handleRemoveApiKey()}
                  disabled={savingKey || !apiToken || !groqKeyConfigured}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/50 px-3 py-2 text-xs font-semibold text-rose-600 hover:bg-rose-500/10 disabled:opacity-40 dark:text-rose-300"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Remove API Key
                </button>
              </div>
            </label>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => void handleTestCloud()}
                disabled={testingCloud || !apiToken || !groqKeyConfigured}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
              >
                <Wifi className="h-3.5 w-3.5" />
                {testingCloud ? "Testing Connection..." : "Test Connection"}
              </button>

              <button
                type="button"
                onClick={() => void handleFetchModels()}
                disabled={loadingModels || !apiToken || !groqKeyConfigured}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingModels ? "animate-spin" : ""}`} />
                {loadingModels ? "Fetching..." : "Fetch Available Models"}
              </button>

              <span className="ml-auto text-xs text-slate-500 dark:text-slate-400">
                Status:{" "}
                <strong
                  className={
                    groqHealth?.available || cloudTestNotice?.ok
                      ? "text-emerald-600 dark:text-emerald-400"
                      : "text-slate-600 dark:text-slate-300"
                  }
                >
                  {cloudTestNotice?.ok
                    ? "Connected"
                    : groqHealth?.available
                      ? "Ready"
                      : groqKeyConfigured
                        ? "Consent / Verification Needed"
                        : "Not Connected"}
                </strong>
              </span>
            </div>

            {cloudTestNotice && (
              <div
                className={`mt-2 flex items-start gap-1.5 text-xs ${
                  cloudTestNotice.ok
                    ? "text-emerald-600 dark:text-emerald-400"
                    : "text-rose-600 dark:text-rose-400"
                }`}
              >
                {cloudTestNotice.ok && <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />}
                <span>
                  {cloudTestNotice.text}
                  {cloudTestNotice.testedAt
                    ? ` (${new Date(cloudTestNotice.testedAt).toLocaleString()})`
                    : ""}
                </span>
              </div>
            )}
          </div>

          {(aiSettings?.groq_model_retired || savedModelUnavailable || selectedModelInFetched === false) && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
              <span>
                Selected model <code>{groqModel}</code>{" "}
                {aiSettings?.groq_model_retired
                  ? "is retired and no longer supported by Groq."
                  : "was not found in your authenticated Groq model list."}{" "}
                {aiSettings?.recommended_groq_model
                  ? `Verified replacement available: ${aiSettings.recommended_groq_model}.`
                  : "Fetch available models and select an active model."}
              </span>
              {groqKeyConfigured && (
                <button
                  type="button"
                  onClick={() => void handleReconcileGroqModel()}
                  disabled={saving || !apiToken}
                  className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                >
                  {aiSettings?.recommended_groq_model
                    ? `Switch to ${aiSettings.recommended_groq_model} & Save`
                    : "Verify & Switch Model"}
                </button>
              )}
            </div>
          )}

          <div className="grid gap-4 md:grid-cols-2">
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Selected Groq Model
              <select
                value={groqModel}
                onChange={(e) => setGroqModel(e.target.value)}
                aria-label="Selected Groq Model"
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
              >
                {modelOptions.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.id}
                    {m.context_window ? ` (${Math.round(m.context_window / 1024)}K ctx)` : ""}
                  </option>
                ))}
              </select>
            </label>

            <div className="rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-700 dark:text-slate-200">
                  Selected Model Info
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                    selectedModelInFetched === true || aiSettings?.groq_model_available === true
                      ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                      : selectedModelInFetched === false || aiSettings?.groq_model_available === false || aiSettings?.groq_model_retired
                        ? "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                        : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                  }`}
                >
                  {selectedModelInFetched === true || aiSettings?.groq_model_available === true
                    ? "Available"
                    : aiSettings?.groq_model_retired
                      ? "Retired"
                      : selectedModelInFetched === false || aiSettings?.groq_model_available === false
                        ? "Not Accessible"
                        : "Unverified"}
                </span>
              </div>
              <p className="mt-1 text-slate-600 dark:text-slate-400">
                Model: <code>{groqModel}</code>
              </p>
              <p className="text-slate-500 dark:text-slate-400">
                {selectedModelMeta?.owned_by ? `Owner: ${selectedModelMeta.owned_by}` : "Free-tier rate limits apply per model/org in Groq Console."}
              </p>
            </div>
          </div>
        </div>

        {/* PRIVACY SECTION */}
        <div className="space-y-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4">
          <h4 className="text-xs font-bold uppercase tracking-wider text-amber-800 dark:text-amber-300">
            Privacy
          </h4>
          <label className="flex items-start gap-3 text-xs">
            <input
              type="checkbox"
              checked={cloudConsent}
              onChange={(e) => setCloudConsent(e.target.checked)}
              className="mt-0.5"
            />
            <div>
              <span className="flex items-center gap-1.5 font-semibold text-amber-800 dark:text-amber-200">
                <ShieldAlert className="h-4 w-4" />
                Allow Cloud Inference (Explicit User Consent)
              </span>
              <p className="mt-1 text-slate-700 dark:text-slate-300">
                Disabled by default so sensitive documents remain strictly on-device. When enabled
                and routed to Groq, only your question, recent chat turns, and the top retrieved
                supporting document excerpts for that query are sent over HTTPS—never the full
                indexed collection or local API credentials.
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
              Circuit Breakers
            </div>
            <p className="mt-1.5 text-slate-600 dark:text-slate-400">
              Local Breaker:{" "}
              <strong>{diagnostics?.circuit_breaker.local?.state ?? "closed"}</strong>
            </p>
            <p className="text-slate-600 dark:text-slate-400">
              Cloud Breaker:{" "}
              <strong>{diagnostics?.circuit_breaker.cloud?.state ?? "closed"}</strong>
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Active local model:{" "}
              <code>{diagnostics?.providers.local?.model_name ?? localModel}</code>
            </p>
            <p className="text-[11px] text-slate-500">
              Active cloud model:{" "}
              <code>{diagnostics?.providers.server?.model_name ?? groqModel}</code>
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
