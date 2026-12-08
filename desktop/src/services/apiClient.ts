import type {
  AISettingsResponse,
  AISettingsUpdatePayload,
  ChatAskResponse,
  ConversationDetail,
  ConversationSummary,
  DetailedHealthResponse,
  DocumentChunkItem,
  DocumentItem,
  DocumentListResponse,
  DocumentPreviewResponse,
  HealthResponse,
  IngestionJob,
  KnowledgeSource,
  MonitoringStatusResponse,
  ProviderPreference,
  ProvidersStatusResponse,
  ReconcileResponse,
  SearchFilters,
  SearchMode,
  SearchResponse,
} from "../types/api";

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = "api_error") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export class EnterpriseApiClient {
  private baseUrl: string;
  private token: string;

  constructor(baseUrl = "http://127.0.0.1:8000", token = "") {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.token = token.trim();
  }

  setConfig(baseUrl: string, token: string): void {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.token = token.trim();
  }

  private async request<T>(
    path: string,
    options: RequestInit & { skipAuth?: boolean } = {}
  ): Promise<T> {
    const { skipAuth = false, headers: customHeaders, ...rest } = options;
    const headers = new Headers(customHeaders);
    if (!headers.has("Content-Type") && rest.body) {
      headers.set("Content-Type", "application/json");
    }
    if (!skipAuth && this.token) {
      headers.set("Authorization", `Bearer ${this.token}`);
    }

    const response = await fetch(`${this.baseUrl}${path}`, {
      ...rest,
      headers,
    });

    if (response.status === 204) {
      return undefined as T;
    }

    const contentType = response.headers.get("content-type") ?? "";
    const isJson = contentType.includes("application/json");
    const body = isJson ? await response.json().catch(() => null) : await response.text().catch(() => "");

    if (!response.ok) {
      const errObj = body && typeof body === "object" && "error" in body ? (body as { error: { code?: string; message?: string } }).error : null;
      const message =
        errObj?.message ||
        (body && typeof body === "object" && "detail" in body
          ? String((body as { detail: unknown }).detail)
          : `Request failed with HTTP ${response.status}`);
      throw new ApiError(message, response.status, errObj?.code || "http_error");
    }

    return body as T;
  }

  getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>("/api/v1/health", { skipAuth: true });
  }

  getDetailedHealth(): Promise<DetailedHealthResponse> {
    return this.request<DetailedHealthResponse>("/api/v1/health/detailed");
  }

  listSources(): Promise<KnowledgeSource[]> {
    return this.request<KnowledgeSource[]>("/api/v1/sources");
  }

  createSource(payload: { folder_path: string; name?: string; auto_sync?: boolean }): Promise<KnowledgeSource> {
    return this.request<KnowledgeSource>("/api/v1/sources", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  pauseSource(sourceId: string): Promise<KnowledgeSource> {
    return this.request<KnowledgeSource>(`/api/v1/sources/${sourceId}/pause`, { method: "POST" });
  }

  resumeSource(sourceId: string): Promise<KnowledgeSource> {
    return this.request<KnowledgeSource>(`/api/v1/sources/${sourceId}/resume`, { method: "POST" });
  }

  scanSource(sourceId: string, runAsync = false): Promise<IngestionJob> {
    return this.request<IngestionJob>(`/api/v1/sources/${sourceId}/scan`, {
      method: "POST",
      body: JSON.stringify({ run_async: runAsync, wait_seconds: runAsync ? 5.0 : 0.0 }),
    });
  }

  deleteSource(sourceId: string): Promise<void> {
    return this.request<void>(`/api/v1/sources/${sourceId}`, { method: "DELETE" });
  }

  listDocuments(params?: {
    source_id?: string;
    extension?: string;
    extraction_status?: string;
    q?: string;
    limit?: number;
    offset?: number;
  }): Promise<DocumentListResponse> {
    const sp = new URLSearchParams();
    if (params?.source_id) sp.set("source_id", params.source_id);
    if (params?.extension) sp.set("extension", params.extension);
    if (params?.extraction_status) sp.set("extraction_status", params.extraction_status);
    if (params?.q) sp.set("q", params.q);
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.offset) sp.set("offset", String(params.offset));
    const qs = sp.toString();
    return this.request<DocumentListResponse>(`/api/v1/documents${qs ? `?${qs}` : ""}`);
  }

  getDocument(documentId: string): Promise<DocumentItem> {
    return this.request<DocumentItem>(`/api/v1/documents/${documentId}`);
  }

  previewDocument(documentId: string, maxPages = 15): Promise<DocumentPreviewResponse> {
    return this.request<DocumentPreviewResponse>(
      `/api/v1/documents/${documentId}/preview?max_pages=${maxPages}`
    );
  }

  getDocumentChunks(documentId: string): Promise<DocumentChunkItem[]> {
    return this.request<DocumentChunkItem[]>(`/api/v1/documents/${documentId}/chunks`);
  }

  reindexDocument(documentId: string): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>(`/api/v1/documents/${documentId}/reindex`, {
      method: "POST",
    });
  }

  deleteDocument(documentId: string): Promise<void> {
    return this.request<void>(`/api/v1/documents/${documentId}`, { method: "DELETE" });
  }

  search(payload: {
    query: string;
    mode?: SearchMode;
    top_k?: number;
    use_reranker?: boolean;
    filters?: SearchFilters;
  }): Promise<SearchResponse> {
    return this.request<SearchResponse>("/api/v1/search", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  askChat(payload: {
    query: string;
    conversation_id?: string | null;
    mode?: SearchMode;
    provider_preference?: ProviderPreference;
    top_k?: number;
    filters?: SearchFilters;
  }): Promise<ChatAskResponse> {
    return this.request<ChatAskResponse>("/api/v1/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  listConversations(): Promise<ConversationSummary[]> {
    return this.request<ConversationSummary[]>("/api/v1/conversations");
  }

  getConversation(conversationId: string): Promise<ConversationDetail> {
    return this.request<ConversationDetail>(`/api/v1/conversations/${conversationId}`);
  }

  renameConversation(conversationId: string, title: string): Promise<ConversationSummary> {
    return this.request<ConversationSummary>(`/api/v1/conversations/${conversationId}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    });
  }

  deleteConversation(conversationId: string): Promise<void> {
    return this.request<void>(`/api/v1/conversations/${conversationId}`, { method: "DELETE" });
  }

  getSettings(): Promise<AISettingsResponse> {
    return this.request<AISettingsResponse>("/api/v1/settings");
  }

  updateSettings(payload: AISettingsUpdatePayload): Promise<AISettingsResponse> {
    return this.request<AISettingsResponse>("/api/v1/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  }

  getProvidersHealth(): Promise<ProvidersStatusResponse> {
    return this.request<ProvidersStatusResponse>("/api/v1/settings/providers/health");
  }

  getMonitoringStatus(): Promise<MonitoringStatusResponse> {
    return this.request<MonitoringStatusResponse>("/api/v1/monitoring/status");
  }

  startMonitoring(): Promise<MonitoringStatusResponse> {
    return this.request<MonitoringStatusResponse>("/api/v1/monitoring/start", { method: "POST" });
  }

  stopMonitoring(): Promise<MonitoringStatusResponse> {
    return this.request<MonitoringStatusResponse>("/api/v1/monitoring/stop", { method: "POST" });
  }

  refreshMonitoring(): Promise<MonitoringStatusResponse> {
    return this.request<MonitoringStatusResponse>("/api/v1/monitoring/refresh", { method: "POST" });
  }

  reconcileMonitoring(runAsync = false): Promise<ReconcileResponse> {
    return this.request<ReconcileResponse>("/api/v1/monitoring/reconcile", {
      method: "POST",
      body: JSON.stringify({ run_async: runAsync }),
    });
  }
}
