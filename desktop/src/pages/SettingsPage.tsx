import { Save, ShieldAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import type { AIMode, AISettingsResponse } from "../types/api";

export function SettingsPage() {
  const { api, apiBaseUrl, apiToken, setConnectionConfig, refreshHealth } = useApp();
  const [urlInput, setUrlInput] = useState(apiBaseUrl);
  const [tokenInput, setTokenInput] = useState(apiToken);

  const [aiSettings, setAiSettings] = useState<AISettingsResponse | null>(null);
  const [aiMode, setAiMode] = useState<AIMode>("local_only");
  const [localModel, setLocalModel] = useState("llama3.2:latest");
  const [cloudModel, setCloudModel] = useState("gpt-4o-mini");
  const [cloudConsent, setCloudConsent] = useState(false);
  const [chunkSize, setChunkSize] = useState(600);
  const [chunkOverlap, setChunkOverlap] = useState(90);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadSettings = useCallback(async () => {
    if (!apiToken) return;
    setError(null);
    try {
      const cfg = await api.getSettings();
      setAiSettings(cfg);
      setAiMode(cfg.ai_mode);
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
        ai_mode: aiMode,
        local_llm_model: localModel,
        cloud_llm_model: cloudModel,
        cloud_consent_granted: cloudConsent,
        chunk_size_tokens: chunkSize,
        chunk_overlap_tokens: chunkOverlap,
      });
      setAiSettings(updated);
      await refreshHealth();
      setNotice("AI provider & chunking settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save AI settings.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h2 className="text-2xl font-bold">Settings & Privacy Controls</h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Configure local backend connection, Ollama/OpenAI routing mode, explicit cloud consent, and chunking defaults.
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

      <form
        onSubmit={(e) => void handleSaveAISettings(e)}
        className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <h3 className="text-sm font-semibold">AI Provider Routing & Privacy Consent</h3>

        <div className="grid gap-4 md:grid-cols-3">
          <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            AI Routing Mode
            <select
              value={aiMode}
              onChange={(e) => setAiMode(e.target.value as AIMode)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="local_only">Local Only (Ollama)</option>
              <option value="hybrid">Hybrid (Ollama primary)</option>
              <option value="cloud_only">Cloud Only (OpenAI)</option>
            </select>
          </label>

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
            OpenAI Cloud Model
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
                Explicit Cloud AI Consent (OpenAI)
              </span>
              <p className="mt-1 text-slate-600 dark:text-slate-300">
                When enabled, retrieved excerpts for queries routed to OpenAI may leave this device.
                Backend OpenAI key configured:{" "}
                <strong>{aiSettings?.openai_key_configured ? "Yes" : "No"}</strong> (keys remain strictly on the backend).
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
          {saving ? "Saving..." : "Save AI & Chunking Settings"}
        </button>
      </form>
    </div>
  );
}
