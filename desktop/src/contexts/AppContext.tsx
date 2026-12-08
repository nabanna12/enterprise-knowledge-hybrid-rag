import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { EnterpriseApiClient } from "../services/apiClient";
import { getLocalRuntimeConfig } from "../services/tauriBridge";
import type { DetailedHealthResponse, HealthResponse, PageId } from "../types/api";

const STORAGE_KEYS = {
  theme: "eka_theme",
  baseUrl: "eka_api_base_url",
  token: "eka_api_token",
  onboarded: "eka_onboarded",
};

interface AppContextValue {
  theme: "dark" | "light";
  toggleTheme: () => void;
  apiBaseUrl: string;
  apiToken: string;
  setConnectionConfig: (baseUrl: string, token: string) => void;
  api: EnterpriseApiClient;
  activePage: PageId;
  setActivePage: (page: PageId) => void;
  selectedDocumentId: string | null;
  openDocumentPreview: (documentId: string) => void;
  activeConversationId: string | null;
  setActiveConversationId: (id: string | null) => void;
  openConversationInChat: (id: string) => void;
  hasCompletedOnboarding: boolean;
  completeOnboarding: () => void;
  health: DetailedHealthResponse | HealthResponse | null;
  healthError: string | null;
  refreshHealth: () => Promise<void>;
}

const AppContext = createContext<AppContextValue | undefined>(undefined);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    const saved = localStorage.getItem(STORAGE_KEYS.theme);
    return saved === "light" ? "light" : "dark";
  });

  const [apiBaseUrl, setApiBaseUrl] = useState<string>(
    () => localStorage.getItem(STORAGE_KEYS.baseUrl) || "http://127.0.0.1:8000"
  );
  const [apiToken, setApiToken] = useState<string>(
    () => localStorage.getItem(STORAGE_KEYS.token) || ""
  );
  const [hasCompletedOnboarding, setHasCompletedOnboarding] = useState<boolean>(
    () => localStorage.getItem(STORAGE_KEYS.onboarded) === "true"
  );

  const [activePage, setActivePage] = useState<PageId>(() =>
    localStorage.getItem(STORAGE_KEYS.onboarded) === "true" ? "dashboard" : "welcome"
  );
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [health, setHealth] = useState<DetailedHealthResponse | HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const api = useMemo(() => new EnterpriseApiClient(apiBaseUrl, apiToken), [apiBaseUrl, apiToken]);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
    localStorage.setItem(STORAGE_KEYS.theme, theme);
  }, [theme]);

  useEffect(() => {
    let active = true;
    if (!apiToken) {
      getLocalRuntimeConfig()
        .then((cfg) => {
          if (!active) return;
          if (cfg.api_base_url) {
            setApiBaseUrl(cfg.api_base_url);
            localStorage.setItem(STORAGE_KEYS.baseUrl, cfg.api_base_url);
          }
          if (cfg.detected_local_token) {
            setApiToken(cfg.detected_local_token);
            localStorage.setItem(STORAGE_KEYS.token, cfg.detected_local_token);
          }
        })
        .catch(() => undefined);
    }
    return () => {
      active = false;
    };
  }, [apiToken]);

  const setConnectionConfig = useCallback((baseUrl: string, token: string) => {
    const cleanUrl = baseUrl.trim().replace(/\/+$/, "") || "http://127.0.0.1:8000";
    const cleanToken = token.trim();
    setApiBaseUrl(cleanUrl);
    setApiToken(cleanToken);
    localStorage.setItem(STORAGE_KEYS.baseUrl, cleanUrl);
    localStorage.setItem(STORAGE_KEYS.token, cleanToken);
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      setHealthError(null);
      if (apiToken) {
        const detailed = await api.getDetailedHealth();
        setHealth(detailed);
      } else {
        const basic = await api.getHealth();
        setHealth(basic);
      }
    } catch (err) {
      setHealthError(err instanceof Error ? err.message : "Backend unreachable");
    }
  }, [api, apiToken]);

  useEffect(() => {
    void refreshHealth();
  }, [refreshHealth]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const openDocumentPreview = useCallback((documentId: string) => {
    setSelectedDocumentId(documentId);
    setActivePage("preview");
  }, []);

  const openConversationInChat = useCallback((id: string) => {
    setActiveConversationId(id);
    setActivePage("chat");
  }, []);

  const completeOnboarding = useCallback(() => {
    setHasCompletedOnboarding(true);
    localStorage.setItem(STORAGE_KEYS.onboarded, "true");
    setActivePage("dashboard");
  }, []);

  const value: AppContextValue = {
    theme,
    toggleTheme,
    apiBaseUrl,
    apiToken,
    setConnectionConfig,
    api,
    activePage,
    setActivePage,
    selectedDocumentId,
    openDocumentPreview,
    activeConversationId,
    setActiveConversationId,
    openConversationInChat,
    hasCompletedOnboarding,
    completeOnboarding,
    health,
    healthError,
    refreshHealth,
  };

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) {
    throw new Error("useApp must be used inside AppProvider");
  }
  return ctx;
}
