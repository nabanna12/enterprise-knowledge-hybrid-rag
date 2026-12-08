import { ExternalLink, FileText, FolderOpen, X } from "lucide-react";
import { useState } from "react";
import { openLocalFile, revealInExplorer } from "../services/tauriBridge";
import type { CitationItem } from "../types/api";

interface CitationDrawerProps {
  citation: CitationItem | null;
  onClose: () => void;
  onPreviewDocument?: (documentId: string) => void;
}

export function CitationDrawer({ citation, onClose, onPreviewDocument }: CitationDrawerProps) {
  const [actionError, setActionError] = useState<string | null>(null);

  if (!citation) {
    return null;
  }

  const handleOpenFile = async () => {
    setActionError(null);
    try {
      await openLocalFile(citation.file_path_snapshot);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not open file.");
    }
  };

  const handleReveal = async () => {
    setActionError(null);
    try {
      await revealInExplorer(citation.file_path_snapshot);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not reveal file.");
    }
  };

  return (
    <aside
      aria-label="Citation Details"
      className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-brand-600 px-2 text-xs font-semibold text-white">
            {citation.reference_number ?? "?"}
          </span>
          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            Source Citation
          </h3>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close citation drawer"
          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-5 text-sm">
        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Document
          </p>
          <p className="mt-1 font-semibold text-slate-900 dark:text-slate-100">
            {citation.file_name_snapshot}
          </p>
          <p className="mt-1 break-all text-xs text-slate-500 dark:text-slate-400">
            {citation.file_path_snapshot}
          </p>
        </div>

        <div className="grid grid-cols-2 gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
          <div>
            <p className="text-xs text-slate-500 dark:text-slate-400">Page</p>
            <p className="font-medium text-slate-900 dark:text-slate-100">
              {citation.page_number ?? "N/A"}
            </p>
          </div>
          <div>
            <p className="text-xs text-slate-500 dark:text-slate-400">Relevance Score</p>
            <p className="font-medium text-slate-900 dark:text-slate-100">
              {citation.relevance_score !== null ? citation.relevance_score.toFixed(4) : "—"}
            </p>
          </div>
        </div>

        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Supporting Excerpt
          </p>
          <blockquote className="mt-2 rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-sm leading-relaxed text-slate-700 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-300">
            {citation.excerpt}
          </blockquote>
        </div>

        {actionError && (
          <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-600 dark:text-amber-300">
            {actionError}
          </div>
        )}
      </div>

      <div className="flex flex-wrap gap-2 border-t border-slate-200 p-4 dark:border-slate-800">
        {citation.document_id && onPreviewDocument && (
          <button
            type="button"
            onClick={() => onPreviewDocument(citation.document_id!)}
            className="inline-flex flex-1 items-center justify-center gap-2 rounded-lg bg-brand-600 px-3 py-2 text-xs font-medium text-white hover:bg-brand-700"
          >
            <FileText className="h-3.5 w-3.5" />
            Preview in App
          </button>
        )}
        <button
          type="button"
          onClick={() => void handleOpenFile()}
          className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          <ExternalLink className="h-3.5 w-3.5" />
          Open File
        </button>
        <button
          type="button"
          onClick={() => void handleReveal()}
          className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          <FolderOpen className="h-3.5 w-3.5" />
          Explorer
        </button>
      </div>
    </aside>
  );
}
