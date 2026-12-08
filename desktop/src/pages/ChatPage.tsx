import { AlertCircle, BookOpen, PlusCircle, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { CitationDrawer } from "../components/CitationDrawer";
import { useApp } from "../contexts/AppContext";
import type {
  CitationItem,
  KnowledgeSource,
  MessageItem,
  ProviderPreference,
  SearchMode,
} from "../types/api";

export function ChatPage() {
  const {
    api,
    activeConversationId,
    setActiveConversationId,
    openDocumentPreview,
  } = useApp();
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [providerPref, setProviderPref] = useState<ProviderPreference>("auto");
  const [sourceId, setSourceId] = useState("");
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [selectedCitation, setSelectedCitation] = useState<CitationItem | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listSources().then(setSources).catch(() => undefined);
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

  const handleNewChat = () => {
    setActiveConversationId(null);
    setMessages([]);
    setSelectedCitation(null);
    setError(null);
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || sending) return;

    setSending(true);
    setError(null);
    try {
      const res = await api.askChat({
        query: trimmed,
        conversation_id: activeConversationId,
        mode,
        provider_preference: providerPref,
        top_k: 5,
        filters: sourceId ? { source_ids: [sourceId] } : undefined,
      });
      setActiveConversationId(res.conversation_id);
      setQuery("");
      const detail = await api.getConversation(res.conversation_id);
      setMessages(detail.messages);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat request failed.");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex h-[calc(100vh-3rem)] flex-col">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold">Grounded RAG Chat</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Document-grounded answers with clickable source citations and prompt-injection protection.
          </p>
        </div>
        <button
          type="button"
          onClick={handleNewChat}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
        >
          <PlusCircle className="h-3.5 w-3.5" />
          New Chat
        </button>
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
        <select
          value={mode}
          onChange={(e) => setMode(e.target.value as SearchMode)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
          aria-label="Retrieval Mode"
        >
          <option value="hybrid">Retrieval: Hybrid</option>
          <option value="keyword">Retrieval: Keyword</option>
          <option value="semantic">Retrieval: Semantic</option>
        </select>

        <select
          value={providerPref}
          onChange={(e) => setProviderPref(e.target.value as ProviderPreference)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-900"
          aria-label="Provider Preference"
        >
          <option value="auto">Provider: Auto (Policy)</option>
          <option value="local">Provider: Local Ollama</option>
          <option value="cloud">Provider: Cloud OpenAI (Consent Required)</option>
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
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-center text-slate-500">
            <BookOpen className="h-10 w-10 text-slate-400" />
            <p className="mt-3 text-sm font-medium">Ask a question grounded in your indexed documents</p>
            <p className="mt-1 max-w-md text-xs">
              Every answer links directly to supporting document excerpts. When evidence is missing,
              the assistant refuses instead of guessing.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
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
                      {msg.provider_name || "assistant"}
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
          ))
        )}
      </div>

      {error && (
        <div className="mt-3 flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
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
        <button
          type="submit"
          disabled={sending || !query.trim()}
          className="inline-flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
        >
          <Send className="h-4 w-4" />
          {sending ? "Thinking..." : "Ask"}
        </button>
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
