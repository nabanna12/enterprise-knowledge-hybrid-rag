import { ArrowLeft, ExternalLink, FolderOpen, Layers } from "lucide-react";
import { useEffect, useState } from "react";
import { useApp } from "../contexts/AppContext";
import { openLocalFile, revealInExplorer } from "../services/tauriBridge";
import type { DocumentChunkItem, DocumentPreviewResponse } from "../types/api";

export function PreviewPage() {
  const { api, selectedDocumentId, setActivePage } = useApp();
  const [preview, setPreview] = useState<DocumentPreviewResponse | null>(null);
  const [chunks, setChunks] = useState<DocumentChunkItem[]>([]);
  const [tab, setTab] = useState<"pages" | "chunks">("pages");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedDocumentId) return;
    let active = true;
    setLoading(true);
    setError(null);
    Promise.all([
      api.previewDocument(selectedDocumentId, 20),
      api.getDocumentChunks(selectedDocumentId),
    ])
      .then(([prevRes, chunkRes]) => {
        if (!active) return;
        setPreview(prevRes);
        setChunks(chunkRes);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load document preview.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [api, selectedDocumentId]);

  if (!selectedDocumentId) {
    return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={() => setActivePage("documents")}
          className="inline-flex items-center gap-2 text-sm text-brand-500 hover:underline"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Documents
        </button>
        <p className="text-sm text-slate-500">Select a document from the Documents view to preview it.</p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => setActivePage("documents")}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Documents
        </button>

        {preview && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void openLocalFile(preview.file_path).catch((e) => setError(String(e)))}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              Open File
            </button>
            <button
              type="button"
              onClick={() => void revealInExplorer(preview.file_path).catch((e) => setError(String(e)))}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              <FolderOpen className="h-3.5 w-3.5" />
              Explorer
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-600 dark:text-rose-300">
          {error}
        </div>
      )}

      {loading ? (
        <p className="text-sm text-slate-500">Loading read-only document preview...</p>
      ) : preview ? (
        <>
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <h2 className="text-xl font-bold">{preview.file_name}</h2>
            <p className="mt-1 break-all text-xs text-slate-500 dark:text-slate-400">
              {preview.file_path}
            </p>
            <div className="mt-3 flex flex-wrap gap-2 text-xs">
              <span className="rounded bg-slate-100 px-2 py-0.5 dark:bg-slate-800">
                Pages: {preview.page_count}
              </span>
              <span className="rounded bg-slate-100 px-2 py-0.5 dark:bg-slate-800">
                Chunks: {chunks.length}
              </span>
              <span className="rounded bg-slate-100 px-2 py-0.5 dark:bg-slate-800">
                OCR: {preview.ocr_used ? "Yes" : "No"}
              </span>
            </div>
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setTab("pages")}
              className={`rounded-lg px-4 py-2 text-xs font-semibold ${
                tab === "pages"
                  ? "bg-brand-600 text-white"
                  : "border border-slate-300 dark:border-slate-700"
              }`}
            >
              Extracted Pages ({preview.pages.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("chunks")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold ${
                tab === "chunks"
                  ? "bg-brand-600 text-white"
                  : "border border-slate-300 dark:border-slate-700"
              }`}
            >
              <Layers className="h-3.5 w-3.5" />
              Indexed Chunks ({chunks.length})
            </button>
          </div>

          {tab === "pages" ? (
            <div className="space-y-4">
              {preview.pages.map((page) => (
                <article
                  key={page.page_number}
                  className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
                    <span className="font-semibold">Page {page.page_number}</span>
                    {page.ocr_used && <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-500">OCR</span>}
                  </div>
                  <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-slate-700 dark:text-slate-300">
                    {page.text || "(empty page)"}
                  </pre>
                </article>
              ))}
            </div>
          ) : (
            <div className="space-y-3">
              {chunks.map((ch) => (
                <div
                  key={ch.id}
                  className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                    <span className="font-semibold">Chunk #{ch.chunk_index}</span>
                    <span>Tokens: {ch.token_count}</span>
                    {ch.page_number !== null && <span>Page {ch.page_number}</span>}
                    {ch.section_heading && <span>Section: {ch.section_heading}</span>}
                    <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-500">
                      {ch.has_embedding ? `${ch.embedding_model} (${ch.embedding_dimension}d)` : "No embedding"}
                    </span>
                  </div>
                  <p className="whitespace-pre-wrap text-sm text-slate-700 dark:text-slate-300">
                    {ch.content}
                  </p>
                </div>
              ))}
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}
