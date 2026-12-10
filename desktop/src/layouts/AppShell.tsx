import React from "react";
import {
  BarChart3,
  FileText,
  FolderKanban,
  GitCompareArrows,
  History,
  LayoutDashboard,
  MessageSquare,
  Moon,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";
import { useApp } from "../contexts/AppContext";
import type { PageId } from "../types/api";

interface NavItem {
  id: PageId;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

const NAV_ITEMS: NavItem[] = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "sources", label: "Sources", icon: FolderKanban },
  { id: "documents", label: "Documents", icon: FileText },
  { id: "search", label: "Hybrid Search", icon: Search },
  { id: "search-comparison", label: "Search Comparison", icon: GitCompareArrows },
  { id: "evaluation", label: "Retrieval Evaluation", icon: BarChart3 },
  { id: "chat", label: "RAG Chat", icon: MessageSquare },
  { id: "history", label: "History", icon: History },
  { id: "settings", label: "Settings", icon: Settings },
  { id: "welcome", label: "Onboarding", icon: Sparkles },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { activePage, setActivePage, theme, toggleTheme, health, apiToken, refreshHealth } =
    useApp();

  const isHealthy = health?.status === "ok";
  const aiMode = health && "ai_mode" in health ? health.ai_mode : "local_only";

  return (
    <div className="flex h-screen overflow-hidden bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-3 border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-sm font-bold leading-tight">Enterprise Knowledge</h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">Local-First RAG</p>
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-3" aria-label="Main Navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const selected =
              activePage === item.id || (activePage === "preview" && item.id === "documents");
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActivePage(item.id)}
                className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition ${
                  selected
                    ? "bg-brand-600 text-white shadow-sm"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="space-y-3 border-t border-slate-200 p-4 text-xs dark:border-slate-800">
          <div className="flex items-center justify-between">
            <span className="text-slate-500 dark:text-slate-400">Backend</span>
            <span
              className={`inline-flex items-center gap-1.5 font-medium ${
                isHealthy ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600 dark:text-amber-400"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  isHealthy ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              {isHealthy ? "Connected" : "Check Health"}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-500 dark:text-slate-400">AI Mode</span>
            <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
              {aiMode}
            </span>
          </div>
          {!apiToken && (
            <button
              type="button"
              onClick={() => setActivePage("settings")}
              className="w-full rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-left text-[11px] font-medium text-amber-700 dark:text-amber-300"
            >
              API token missing — configure in Settings
            </button>
          )}
          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              onClick={toggleTheme}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              {theme === "dark" ? "Light" : "Dark"}
            </button>
            <button
              type="button"
              onClick={() => void refreshHealth()}
              aria-label="Refresh backend status"
              className="inline-flex items-center justify-center rounded-lg border border-slate-200 p-1.5 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto p-6">{children}</main>
    </div>
  );
}
