import { Edit3, MessageSquare, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import type { ConversationSummary } from "../types/api";

export function HistoryPage() {
  const { api, openConversationInChat } = useApp();
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setConversations(await api.listConversations());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load conversation history.");
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const handleRename = async (id: string) => {
    if (!draftTitle.trim()) return;
    setError(null);
    try {
      await api.renameConversation(id, draftTitle.trim());
      setEditingId(null);
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rename conversation.");
    }
  };

  const handleDelete = async (id: string) => {
    setError(null);
    try {
      await api.deleteConversation(id);
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete conversation.");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold">Conversation History</h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Resume, rename, or remove persisted RAG chat sessions and their citations.
        </p>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-600 dark:text-rose-300">
          {error}
        </div>
      )}

      {loading && conversations.length === 0 ? (
        <p className="text-sm text-slate-500">Loading conversations...</p>
      ) : conversations.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-700">
          No saved conversations yet. Start a session in RAG Chat.
        </div>
      ) : (
        <div className="space-y-3">
          {conversations.map((conv) => (
            <div
              key={conv.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="min-w-0 flex-1">
                {editingId === conv.id ? (
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={draftTitle}
                      onChange={(e) => setDraftTitle(e.target.value)}
                      className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-950"
                    />
                    <button
                      type="button"
                      onClick={() => void handleRename(conv.id)}
                      className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white"
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingId(null)}
                      className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs dark:border-slate-700"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <>
                    <h3 className="truncate font-semibold">{conv.title}</h3>
                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      Messages: {conv.message_count} · Mode: {conv.ai_mode}
                    </p>
                  </>
                )}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => openConversationInChat(conv.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  Open
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditingId(conv.id);
                    setDraftTitle(conv.title);
                  }}
                  aria-label="Rename conversation"
                  className="rounded-lg border border-slate-300 p-1.5 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                >
                  <Edit3 className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => void handleDelete(conv.id)}
                  aria-label="Delete conversation"
                  className="rounded-lg border border-rose-500/40 p-1.5 text-rose-500 hover:bg-rose-500/10"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
