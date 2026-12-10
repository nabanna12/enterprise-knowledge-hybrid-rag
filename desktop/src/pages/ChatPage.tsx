import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  PlusCircle,
  RefreshCw,
  Send,
  Shield,
  Square,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { CitationDrawer } from "../components/CitationDrawer";
import { useApp } from "../contexts/AppContext";
import type {
  AISettingsResponse,
  CitationItem,
  InferenceMode,
  KnowledgeSource,
  MessageItem,
  SearchMode,
} from "../types/api";

type StreamRunState = "idle" | "streaming" | "completed" | "interrupted" | "failed";

function normalizeSettingMode(mode?: string | null): InferenceMode {
  if (mode === "local" || mode === "local_only") return "local";
  if (mode === "cloud" || mode === "cloud_only") return "cloud";
  if (mode === "server") return "server";
  return "auto";
}

function formatProviderName(name?: string | null, label?: string | null): string {
  if (label) return label;
  if (name === "groq") return "Groq Cloud AI";
  if (name === "ollama" || name === "local") return "Local AI";
  if (name === "server" || name === "remote") return "Remote Server AI";
  if (name === "openai" || name === "cloud") return "Cloud AI";
  return name || "Local AI";
}

export function ChatPage() {
  const {
    api,
    activeConversationId,
    setActiveConversationId,
    openDocumentPreview,
  } = useApp();
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [query, setQuery] = useState("");
  const [retrievalMode, setRetrievalMode] = useState<SearchMode>("hybrid");
  const [inferenceModeOverride, setInferenceModeOverride] = useState<"" | InferenceMode>("");
  const [keepQueryLocalOnly, setKeepQueryLocalOnly] = useState(false);
  const [useStreaming, setUseStreaming] = useState(true);
  const [settingsSnapshot, setSettingsSnapshot] = useState<AISettingsResponse | null>(null);
  const [sourceId, setSourceId] = useState("");
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [selectedCitation, setSelectedCitation] = useState<CitationItem | null>(null);

  const [sending, setSending] = useState(false);
  const [runState, setRunState] = useState<StreamRunState>("idle");
  const [statusLabel, setStatusLabel] = useState<string>("");
  const [activeProviderLabel, setActiveProviderLabel] = useState<string>("Local AI");
  const [fallbackNotice, setFallbackNotice] = useState<string | null>(null);
  const [streamingText, setStreamingText] = useState("");
  const [streamingProviderLabel, setStreamingProviderLabel] = useState<string | null>(null);
  const [streamingModel, setStreamingModel] = useState<string | null>(null);
  const [streamingCitations, setStreamingCitations] = useState<CitationItem[]>([]);
  const [lastSubmittedQuery, setLastSubmittedQuery] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    api.listSources().then(setSources).catch(() => undefined);
    api
      .getSettings()
      .then((cfg) => {
        setSettingsSnapshot(cfg);
        const mode = normalizeSettingMode(cfg.ai_mode);
        if (mode === "cloud" && cfg.cloud_consent_granted) {
          setActiveProviderLabel("Groq Cloud AI");
        } else {
          setActiveProviderLabel("Local AI");
        }
      })
      .catch(() => undefined);
  }, [api]);

  useEffect(() => {
    if (!activeConversationId) {
      setMessages([]);
      return;
    }
    let active = true;
    api
      .getConversation(activeConversationId)
      .then((detail) => {
        if (active) setMessages(detail.messages);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load conversation.");
      });
    return () => {
      active = false;
    };
  }, [activeConversationId, api]);

  const effectiveMode: InferenceMode =
    inferenceModeOverride || normalizeSettingMode(settingsSnapshot?.ai_mode);
  const cloudConsentEnabled = Boolean(settingsSnapshot?.cloud_consent_granted);
  const cloudAllowedForQuery =
    effectiveMode !== "local" && cloudConsentEnabled && !keepQueryLocalOnly;

  const handleNewChat = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setActiveConversationId(null);
    setMessages([]);
    setSelectedCitation(null);
    setStreamingText("");
    setStreamingCitations([]);
    setFallbackNotice(null);
    setRunState("idle");
    setStatusLabel("");
    setError(null);
  };

  const handleCancel = () => {
    abortRef.current?.abort();
    setRunState("interrupted");
    setStatusLabel("Generation stopped by user.");
    setSending(false);
  };

  const executeQuery = async (trimmed: string) => {
    if (!trimmed || sending) return;

    setLastSubmittedQuery(trimmed);
    setSending(true);
    setError(null);
    setFallbackNotice(null);
    setStreamingText("");
    setStreamingCitations([]);
    setStreamingProviderLabel(null);
    setStreamingModel(null);
    setRunState("streaming");
    setStatusLabel(`Retrieving indexed evidence (${effectiveMode.toUpperCase()} mode)...`);

    const optimisticUserMsg: MessageItem = {
      id: `pending-user-${Date.now()}`,
      conversation_id: activeConversationId ?? "pending",
      role: "user",
      content: trimmed,
      provider_name: null,
      model_name: null,
      token_usage: {},
      latency_ms: null,
      created_at: new Date().toISOString(),
      citations: [],
    };
    setMessages((prev) => [...prev, optimisticUserMsg]);

    // Never send allow_remote: true from frontend; only pass allow_remote: false when user restricts query locally
    const allowRemoteParam = keepQueryLocalOnly ? false : undefined;

    if (!useStreaming) {
      try {
        const res = await api.generateInference({
          query: trimmed,
          mode: effectiveMode,
          stream: false,
          ...(allowRemoteParam !== undefined ? { allow_remote: allowRemoteParam } : {}),
          conversation_id: activeConversationId,
          retrieval_mode: retrievalMode,
          top_k: 5,
          filters: sourceId ? { source_ids: [sourceId] } : undefined,
        });
        const provLabel = formatProviderName(res.provider_name || res.provider, res.provider_label);
        setActiveProviderLabel(provLabel);
        setActiveConversationId(res.conversation_id);
        setQuery("");
        if (res.fallback_used && res.fallback_notice) {
          setFallbackNotice(res.fallback_notice);
        }
        setRunState("completed");
        setStatusLabel(`Completed via ${provLabel} (${res.total_time_ms} ms)`);
        const detail = await api.getConversation(res.conversation_id);
        setMessages(detail.messages);
      } catch (err) {
        setRunState("failed");
        setStatusLabel("Generation failed.");
        setError(err instanceof Error ? err.message : "Inference request failed.");
      } finally {
        setSending(false);
      }
      return;
    }

    const controller = new AbortController();
    abortRef.current = controller;
    let resolvedConvId = activeConversationId;
    let streamFinished = false;
    let streamInterrupted = false;

    try {
      await api.streamInference(
        {
          query: trimmed,
          mode: effectiveMode,
          stream: true,
          ...(allowRemoteParam !== undefined ? { allow_remote: allowRemoteParam } : {}),
          conversation_id: activeConversationId,
          retrieval_mode: retrievalMode,
          top_k: 5,
          filters: sourceId ? { source_ids: [sourceId] } : undefined,
        },
        {
          onMeta: (meta) => {
            resolvedConvId = meta.conversation_id;
            setActiveConversationId(meta.conversation_id);
            const label = formatProviderName(meta.provider_name || meta.provider, meta.provider_label);
            setStreamingProviderLabel(label);
            setActiveProviderLabel(label);
            setStreamingModel(meta.model);
            if (meta.fallback_used && meta.fallback_notice) {
              setFallbackNotice(meta.fallback_notice);
            }
            setStatusLabel(
              `Generating via ${label}${meta.model ? ` (${meta.model})` : ""} · Retrieval ${meta.retrieval_ms} ms`
            );
          },
          onToken: (text) => {
            setStreamingText((prev) => prev + text);
          },
          onCitations: (citations) => {
            setStreamingCitations(citations);
          },
          onDone: (done) => {
            streamFinished = true;
            resolvedConvId = done.conversation_id;
            setActiveConversationId(done.conversation_id);
            const label = formatProviderName(done.provider_name || done.provider, done.provider_label);
            setActiveProviderLabel(label);
            setRunState("completed");
            const tpsText = done.tokens_per_second ? ` · ${done.tokens_per_second} tok/s` : "";
            setStatusLabel(`Completed via ${label} (${done.total_time_ms} ms${tpsText})`);
            setQuery("");
          },
          onInterrupted: (ev) => {
            streamInterrupted = true;
            setRunState("interrupted");
            setStatusLabel(ev.message || "Response interrupted mid-stream.");
            setError(
              ev.message ||
                "Streaming connection interrupted. Partial answer preserved; retry below."
            );
          },
          onError: (msg) => {
            setRunState("failed");
            setStatusLabel("Generation failed.");
            setError(msg);
          },
        },
        controller.signal
      );

      if (resolvedConvId && streamFinished && !streamInterrupted) {
        const detail = await api.getConversation(resolvedConvId);
        setMessages(detail.messages);
        setStreamingText("");
        setStreamingCitations([]);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setRunState("interrupted");
        setStatusLabel("Generation cancelled.");
      } else {
        setRunState("failed");
        setStatusLabel("Generation failed.");
        setError(err instanceof Error ? err.message : "Streaming request failed.");
      }
    } finally {
      abortRef.current = null;
      setSending(false);
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    await executeQuery(query.trim());
  };

  return (
    <div className="flex h-[calc(100vh-3rem)] flex-col">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold">Grounded RAG Chat</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Active Provider: <strong>{activeProviderLabel}</strong> · Document-grounded citations with prompt-injection defense.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
              cloudAllowedForQuery
                ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                : "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
            }`}
          >
            <Shield className="h-3.5 w-3.5" />
            {cloudAllowedForQuery ? "Cloud Permitted (Settings)" : "Local Processing Only"}
          </span>
          <button
            type="button"
            onClick={handleNewChat}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
          >
            <PlusCircle className="h-3.5 w-3.5" />
            New Chat
          </button>
        </div>
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
        <select
          value={inferenceModeOverride}
          onChange={(e) => setInferenceModeOverride(e.target.value as "" | InferenceMode)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
          aria-label="AI Inference Mode"
        >
          <option value="">
            AI Mode: Settings ({normalizeSettingMode(settingsSnapshot?.ai_mode).toUpperCase()})
          </option>
          <option value="auto">AI Mode: Automatic (Local First)</option>
          <option value="local">AI Mode: Local AI (Ollama)</option>
          <option value="cloud">AI Mode: Groq Cloud AI (Consent Req.)</option>
          <option value="server">AI Mode: Remote Server AI</option>
        </select>

        <select
          value={retrievalMode}
          onChange={(e) => setRetrievalMode(e.target.value as SearchMode)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
          aria-label="Retrieval Mode"
        >
          <option value="hybrid">Retrieval: Hybrid</option>
          <option value="keyword">Retrieval: Keyword</option>
          <option value="semantic">Retrieval: Semantic</option>
        </select>

        <select
          value={sourceId}
          onChange={(e) => setSourceId(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
          aria-label="Scope Source Folder"
        >
          <option value="">Scope: All Authorized Folders</option>
          {sources.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>

        <label className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900">
          <input
            type="checkbox"
            checked={keepQueryLocalOnly}
            onChange={(e) => setKeepQueryLocalOnly(e.target.checked)}
            disabled={effectiveMode === "local"}
          />
          <span>Local Only Query</span>
        </label>

        <label className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900">
          <input
            type="checkbox"
            checked={useStreaming}
            onChange={(e) => setUseStreaming(e.target.checked)}
          />
          <span>Stream</span>
        </label>
      </div>

      {fallbackNotice && (
        <div className="mb-2 flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{fallbackNotice}</span>
        </div>
      )}

      <div className="flex-1 space-y-4 overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        {messages.length === 0 && !streamingText ? (
          <div className="flex h-full flex-col items-center justify-center text-center text-slate-500">
            <BookOpen className="h-10 w-10 text-slate-400" />
            <p className="mt-3 text-sm font-medium">Ask a question grounded in your indexed documents</p>
            <p className="mt-1 max-w-md text-xs">
              Every answer links directly to supporting document excerpts. When evidence is missing,
              the assistant refuses instead of guessing.
            </p>
          </div>
        ) : (
          <>
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-3xl rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                    msg.role === "user"
                      ? "bg-brand-600 text-white"
                      : "border border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-800 dark:bg-slate-950/80 dark:text-slate-200"
                  }`}
                >
                  <p className="whitespace-pre-wrap">{msg.content}</p>
                  {msg.role === "assistant" && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-slate-200/70 pt-2 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
                      <span>
                        {formatProviderName(msg.provider_name)}
                        {msg.model_name ? ` (${msg.model_name})` : ""}
                      </span>
                      {msg.latency_ms !== null && <span>· {msg.latency_ms} ms</span>}
                    </div>
                  )}
                  {msg.citations.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {msg.citations.map((cit) => (
                        <button
                          key={cit.id}
                          type="button"
                          onClick={() => setSelectedCitation(cit)}
                          className="inline-flex items-center gap-1 rounded-full border border-brand-500/40 bg-brand-500/10 px-2.5 py-0.5 text-xs font-medium text-brand-600 hover:bg-brand-500/20 dark:text-brand-300"
                        >
                          [{cit.reference_number ?? "?"}] {cit.file_name_snapshot}
                          {cit.page_number !== null ? ` p.${cit.page_number}` : ""}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}

            {(streamingText || runState === "streaming") && (
              <div className="flex flex-col items-start">
                <div className="max-w-3xl rounded-2xl border border-brand-500/30 bg-slate-50 px-4 py-3 text-sm leading-relaxed text-slate-800 dark:bg-slate-950/80 dark:text-slate-200">
                  <p className="whitespace-pre-wrap">
                    {streamingText || "Waiting for first token..."}
                  </p>
                  <div className="mt-2 flex items-center gap-2 border-t border-slate-200/70 pt-2 text-[11px] text-slate-500 dark:border-slate-800">
                    <span>
                      {streamingProviderLabel || activeProviderLabel}
                      {streamingModel ? ` (${streamingModel})` : ""}
                    </span>
                    <span>· {runState === "interrupted" ? "Interrupted" : "Streaming"}</span>
                  </div>
                  {streamingCitations.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {streamingCitations.map((cit) => (
                        <button
                          key={cit.id || `${cit.chunk_id}-${cit.reference_number}`}
                          type="button"
                          onClick={() => setSelectedCitation(cit)}
                          className="inline-flex items-center gap-1 rounded-full border border-brand-500/40 bg-brand-500/10 px-2.5 py-0.5 text-xs font-medium text-brand-600 hover:bg-brand-500/20 dark:text-brand-300"
                        >
                          [{cit.reference_number ?? "?"}] {cit.file_name_snapshot}
                          {cit.page_number !== null ? ` p.${cit.page_number}` : ""}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {statusLabel && (
        <div className="mt-2 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            {runState === "completed" && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />}
            <span>{statusLabel}</span>
          </span>
          {(runState === "interrupted" || runState === "failed") && lastSubmittedQuery && !sending && (
            <button
              type="button"
              onClick={() => void executeQuery(lastSubmittedQuery)}
              className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <RefreshCw className="h-3 w-3" />
              Retry
            </button>
          )}
        </div>
      )}

      {error && (
        <div className="mt-2 flex items-center justify-between gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
          {lastSubmittedQuery && !sending && (
            <button
              type="button"
              onClick={() => void executeQuery(lastSubmittedQuery)}
              className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-rose-400/50 px-2.5 py-1 font-semibold hover:bg-rose-500/15"
            >
              <RefreshCw className="h-3 w-3" />
              Retry
            </button>
          )}
        </div>
      )}

      <form onSubmit={(e) => void handleSend(e)} className="mt-3 flex gap-2">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Ask a question about your authorized knowledge base..."
          className="flex-1 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm dark:border-slate-700 dark:bg-slate-900"
        />
        {sending ? (
          <button
            type="button"
            onClick={handleCancel}
            className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-rose-700"
          >
            <Square className="h-4 w-4" />
            Stop
          </button>
        ) : (
          <button
            type="submit"
            disabled={!query.trim()}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            Ask
          </button>
        )}
      </form>

      <CitationDrawer
        citation={selectedCitation}
        onClose={() => setSelectedCitation(null)}
        onPreviewDocument={(docId) => {
          setSelectedCitation(null);
          openDocumentPreview(docId);
        }}
      />
    </div>
  );
}
