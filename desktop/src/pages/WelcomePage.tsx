import { ArrowRight, CheckCircle2, Database, Lock, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useApp } from "../contexts/AppContext";

export function WelcomePage() {
  const { apiBaseUrl, apiToken, setConnectionConfig, health, refreshHealth, completeOnboarding } =
    useApp();
  const [urlInput, setUrlInput] = useState(apiBaseUrl);
  const [tokenInput, setTokenInput] = useState(apiToken);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);

  const handleVerify = async () => {
    setTesting(true);
    setStatusMessage(null);
    setConnectionConfig(urlInput, tokenInput);
    try {
      await refreshHealth();
      setStatusMessage("Connection settings saved and backend health checked.");
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Failed to verify connection.");
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6 py-4">
      <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-600 text-white">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <div>
            <h2 className="text-2xl font-bold">Welcome to Enterprise Knowledge AI</h2>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Private, local-first hybrid search and grounded RAG for your authorized Windows folders.
            </p>
          </div>
        </div>

        <div className="mt-6 grid gap-4 md:grid-cols-3">
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
            <Lock className="h-5 w-5 text-brand-500" />
            <h3 className="mt-2 text-sm font-semibold">Zero Silent Cloud Calls</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Runs locally with Ollama and CPU embeddings by default. OpenAI is disabled until explicit consent.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
            <Database className="h-5 w-5 text-emerald-500" />
            <h3 className="mt-2 text-sm font-semibold">Hybrid RRF + Reranking</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Combines PostgreSQL Full-Text Search, pgvector cosine similarity, and Cross-Encoder precision.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
            <CheckCircle2 className="h-5 w-5 text-violet-500" />
            <h3 className="mt-2 text-sm font-semibold">Cited & Grounded Answers</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Every answer includes verifiable file and page citations and refuses when evidence is insufficient.
            </p>
          </div>
        </div>

        <div className="mt-8 space-y-4 rounded-xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-950/60">
          <h3 className="text-sm font-semibold">Local Backend Connection</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Backend URL (127.0.0.1 only)
              <input
                type="url"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
            </label>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300">
              Local API Auth Token
              <input
                type="password"
                placeholder="Paste LOCAL_API_AUTH_TOKEN"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="text-xs text-slate-600 dark:text-slate-300">
              Current backend status:{" "}
              <span className="font-semibold">
                {health ? health.status.toUpperCase() : "Not connected yet"}
              </span>
            </div>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => void handleVerify()}
                disabled={testing}
                className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                {testing ? "Checking..." : "Save & Verify Connection"}
              </button>
              <button
                type="button"
                onClick={completeOnboarding}
                className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700"
              >
                Open Dashboard
                <ArrowRight className="h-4 w-4" />
              </button>
            </div>
          </div>
          {statusMessage && (
            <p className="text-xs text-slate-600 dark:text-slate-300">{statusMessage}</p>
          )}
        </div>
      </div>
    </div>
  );
}
