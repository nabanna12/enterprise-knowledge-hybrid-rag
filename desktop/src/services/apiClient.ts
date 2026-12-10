import type {
  AISettingsResponse,
  AISettingsUpdatePayload,
  BenchmarkCompareResponse,
  BenchmarkConfigCode,
  BenchmarkProgress,
  BenchmarkQueryResultsPage,
  BenchmarkRunDetail,
  BenchmarkRunsListResponse,
  CandidateChunkItem,
  CapabilitiesResponse,
  ChatAskResponse,
  CloudConnectionTestResponse,
  CloudModelsListResponse,
  ConversationDetail,
  ConversationSummary,
  CorpusReadiness,
  DetailedHealthResponse,
  DocumentChunkItem,
  DocumentItem,
  DocumentListResponse,
  DocumentPreviewResponse,
  EvalDatasetDetail,
  EvalDatasetSummary,
  EvalQueryCategory,
  EvalQueryItem,
  EvalRelevanceLabel,
  GroqApiKeyStatusResponse,
  HealthResponse,
  InferenceDiagnosticsResponse,
  InferenceGeneratePayload,
  InferenceGenerateResponse,
  InferenceStreamHandlers,
  IngestionJob,
  KnowledgeSource,
  LiveComparisonDetail,
  LiveComparisonHistoryItem,
  LocalConnectionTestResponse,
  MonitoringStatusResponse,
  ProviderPreference,
  ProvidersStatusResponse,
  ReconcileResponse,
  SearchFilters,
  SearchMode,
  SearchResponse,
  SuggestQueriesResponse,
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
      const rawDetail =
        body && typeof body === "object" && "detail" in body
          ? String((body as { detail: unknown }).detail)
          : "";
      let message = errObj?.message || rawDetail || `Request failed with HTTP ${response.status} on ${path}`;
      if (!errObj?.message && response.status === 404 && (!rawDetail || rawDetail === "Not Found")) {
        message = `HTTP 404 Not Found (${path}) — endpoint is missing on the running backend server. Restart the backend so the latest API routes are loaded.`;
      } else if (!errObj?.message && rawDetail) {
        message = `HTTP ${response.status} ${rawDetail} (${path})`;
      }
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

  saveGroqApiKey(apiKey: string): Promise<GroqApiKeyStatusResponse> {
    return this.request<GroqApiKeyStatusResponse>("/api/v1/settings/providers/groq/api-key", {
      method: "PUT",
      body: JSON.stringify({ api_key: apiKey }),
    });
  }

  removeGroqApiKey(): Promise<GroqApiKeyStatusResponse> {
    return this.request<GroqApiKeyStatusResponse>("/api/v1/settings/providers/groq/api-key", {
      method: "DELETE",
    });
  }

  testGroqConnection(): Promise<CloudConnectionTestResponse> {
    return this.request<CloudConnectionTestResponse>("/api/v1/settings/providers/groq/test", {
      method: "POST",
    });
  }

  fetchGroqModels(): Promise<CloudModelsListResponse> {
    return this.request<CloudModelsListResponse>("/api/v1/settings/providers/groq/models");
  }

  reconcileGroqModel(): Promise<AISettingsResponse> {
    return this.request<AISettingsResponse>("/api/v1/settings/providers/groq/reconcile", {
      method: "POST",
    });
  }

  testOllamaConnection(): Promise<LocalConnectionTestResponse> {
    return this.request<LocalConnectionTestResponse>("/api/v1/settings/providers/ollama/test", {
      method: "POST",
    });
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

  getCapabilities(): Promise<CapabilitiesResponse> {
    return this.request<CapabilitiesResponse>("/api/v1/inference/capabilities");
  }

  getDiagnostics(): Promise<InferenceDiagnosticsResponse> {
    return this.request<InferenceDiagnosticsResponse>("/api/v1/inference/diagnostics");
  }

  generateInference(payload: InferenceGeneratePayload): Promise<InferenceGenerateResponse> {
    return this.request<InferenceGenerateResponse>("/api/v1/inference/generate", {
      method: "POST",
      body: JSON.stringify({ ...payload, stream: false }),
    });
  }

  async streamInference(
    payload: InferenceGeneratePayload,
    handlers: InferenceStreamHandlers,
    signal?: AbortSignal
  ): Promise<void> {
    const headers = new Headers({
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    });
    if (this.token) {
      headers.set("Authorization", `Bearer ${this.token}`);
    }

    const isJsdom =
      typeof navigator !== "undefined" && navigator.userAgent.toLowerCase().includes("jsdom");
    const response = await fetch(`${this.baseUrl}/api/v1/inference/generate`, {
      method: "POST",
      headers,
      body: JSON.stringify({ ...payload, stream: true }),
      ...(signal && !isJsdom ? { signal } : {}),
    });

    if (!response.ok) {
      const body = await response.json().catch(() => null);
      const errObj =
        body && typeof body === "object" && "error" in body
          ? (body as { error: { code?: string; message?: string } }).error
          : null;
      const msg =
        errObj?.message ||
        (body && typeof body === "object" && "detail" in body
          ? String((body as { detail: unknown }).detail)
          : `Streaming request failed with HTTP ${response.status}`);
      throw new ApiError(msg, response.status, errObj?.code || "http_error");
    }

    if (!response.body) {
      throw new ApiError("Readable stream not available in response.", 500, "stream_unsupported");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const dispatchFrame = (rawFrame: string) => {
      const lines = rawFrame.split(/\r?\n/);
      let eventName = "message";
      const dataLines: string[] = [];
      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (dataLines.length === 0) return;
      const rawData = dataLines.join("\n");
      let parsed: Record<string, unknown>;
      try {
        parsed = JSON.parse(rawData) as Record<string, unknown>;
      } catch {
        return;
      }

      if (eventName === "meta") {
        handlers.onMeta?.(parsed as unknown as Parameters<NonNullable<InferenceStreamHandlers["onMeta"]>>[0]);
      } else if (eventName === "token") {
        const text = typeof parsed.text === "string" ? parsed.text : "";
        if (text) handlers.onToken?.(text);
      } else if (eventName === "citations") {
        const citations = Array.isArray(parsed.citations) ? parsed.citations : [];
        handlers.onCitations?.(citations as Parameters<NonNullable<InferenceStreamHandlers["onCitations"]>>[0]);
      } else if (eventName === "done") {
        handlers.onDone?.(parsed as unknown as Parameters<NonNullable<InferenceStreamHandlers["onDone"]>>[0]);
      } else if (eventName === "interrupted") {
        handlers.onInterrupted?.(
          parsed as unknown as Parameters<NonNullable<InferenceStreamHandlers["onInterrupted"]>>[0]
        );
      } else if (eventName === "error") {
        const msg = typeof parsed.message === "string" ? parsed.message : "Streaming inference error.";
        handlers.onError?.(msg);
      }
    };

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sepIndex = buffer.search(/\r?\n\r?\n/);
        while (sepIndex !== -1) {
          const frame = buffer.slice(0, sepIndex);
          const sepMatch = buffer.slice(sepIndex).match(/^\r?\n\r?\n/);
          const sepLen = sepMatch ? sepMatch[0].length : 2;
          buffer = buffer.slice(sepIndex + sepLen);
          if (frame.trim()) {
            dispatchFrame(frame);
          }
          sepIndex = buffer.search(/\r?\n\r?\n/);
        }
      }
      if (buffer.trim()) {
        dispatchFrame(buffer);
      }
    } finally {
      reader.releaseLock();
    }
  }

  private async requestDownloadText(path: string): Promise<string> {
    const headers = new Headers();
    if (this.token) {
      headers.set("Authorization", `Bearer ${this.token}`);
    }
    const response = await fetch(`${this.baseUrl}${path}`, { headers });
    if (!response.ok) {
      throw new ApiError(`Export failed with HTTP ${response.status}`, response.status, "export_error");
    }
    return response.text();
  }

  getCorpusReadiness(): Promise<CorpusReadiness> {
    return this.request<CorpusReadiness>("/api/v1/evaluation/corpus-readiness");
  }

  searchCandidateChunks(payload: {
    query_text: string;
    dataset_id?: string;
    query_id?: string;
    top_k?: number;
    include_semantic?: boolean;
  }): Promise<CandidateChunkItem[]> {
    return this.request<CandidateChunkItem[]>("/api/v1/evaluation/chunks/search", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  suggestEvaluationQueries(maxSuggestions = 5): Promise<SuggestQueriesResponse> {
    return this.request<SuggestQueriesResponse>("/api/v1/evaluation/suggest-queries", {
      method: "POST",
      body: JSON.stringify({ max_suggestions: maxSuggestions }),
    });
  }

  listEvalDatasets(): Promise<EvalDatasetSummary[]> {
    return this.request<EvalDatasetSummary[]>("/api/v1/evaluation/datasets");
  }

  createEvalDataset(payload: { name: string; description?: string | null }): Promise<EvalDatasetDetail> {
    return this.request<EvalDatasetDetail>("/api/v1/evaluation/datasets", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  getEvalDataset(datasetId: string): Promise<EvalDatasetDetail> {
    return this.request<EvalDatasetDetail>(`/api/v1/evaluation/datasets/${datasetId}`);
  }

  deleteEvalDataset(datasetId: string): Promise<void> {
    return this.request<void>(`/api/v1/evaluation/datasets/${datasetId}`, { method: "DELETE" });
  }

  exportEvalDatasetText(datasetId: string): Promise<string> {
    return this.requestDownloadText(`/api/v1/evaluation/datasets/${datasetId}/export`);
  }

  importEvalDataset(payload: Record<string, unknown>, nameOverride?: string): Promise<EvalDatasetDetail> {
    return this.request<EvalDatasetDetail>("/api/v1/evaluation/datasets/import", {
      method: "POST",
      body: JSON.stringify({ payload, name_override: nameOverride }),
    });
  }

  addEvalQuery(
    datasetId: string,
    payload: {
      query_text: string;
      category: EvalQueryCategory;
      expected_document_ids?: string[];
      notes?: string | null;
      is_verified?: boolean;
      source?: "human" | "imported" | "suggested";
    }
  ): Promise<EvalQueryItem> {
    return this.request<EvalQueryItem>(`/api/v1/evaluation/datasets/${datasetId}/queries`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  updateEvalQuery(
    datasetId: string,
    queryId: string,
    payload: {
      query_text?: string;
      category?: EvalQueryCategory;
      notes?: string | null;
      is_verified?: boolean;
    }
  ): Promise<EvalQueryItem> {
    return this.request<EvalQueryItem>(`/api/v1/evaluation/datasets/${datasetId}/queries/${queryId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  }

  deleteEvalQuery(datasetId: string, queryId: string): Promise<void> {
    return this.request<void>(`/api/v1/evaluation/datasets/${datasetId}/queries/${queryId}`, {
      method: "DELETE",
    });
  }

  upsertRelevanceLabel(
    datasetId: string,
    queryId: string,
    payload: {
      chunk_id: string;
      document_id: string;
      relevance_grade: number;
      notes?: string | null;
    }
  ): Promise<EvalRelevanceLabel> {
    return this.request<EvalRelevanceLabel>(
      `/api/v1/evaluation/datasets/${datasetId}/queries/${queryId}/labels`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    );
  }

  deleteRelevanceLabel(datasetId: string, queryId: string, chunkId: string): Promise<void> {
    return this.request<void>(
      `/api/v1/evaluation/datasets/${datasetId}/queries/${queryId}/labels/${chunkId}`,
      { method: "DELETE" }
    );
  }

  runBenchmark(payload: {
    dataset_id: string;
    selected_configs?: BenchmarkConfigCode[];
    top_k?: number;
    candidate_k?: number;
    rrf_k?: number;
    repetitions?: number;
    warmup_enabled?: boolean;
    run_async?: boolean;
    notes?: string | null;
  }): Promise<BenchmarkRunDetail> {
    return this.request<BenchmarkRunDetail>("/api/v1/evaluation/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  listBenchmarkRuns(params?: {
    dataset_id?: string;
    limit?: number;
    offset?: number;
  }): Promise<BenchmarkRunsListResponse> {
    const sp = new URLSearchParams();
    if (params?.dataset_id) sp.set("dataset_id", params.dataset_id);
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.offset) sp.set("offset", String(params.offset));
    const qs = sp.toString();
    return this.request<BenchmarkRunsListResponse>(`/api/v1/evaluation/runs${qs ? `?${qs}` : ""}`);
  }

  getBenchmarkRun(runId: string): Promise<BenchmarkRunDetail> {
    return this.request<BenchmarkRunDetail>(`/api/v1/evaluation/runs/${runId}`);
  }

  getBenchmarkProgress(runId: string): Promise<BenchmarkProgress> {
    return this.request<BenchmarkProgress>(`/api/v1/evaluation/runs/${runId}/progress`);
  }

  cancelBenchmarkRun(runId: string): Promise<BenchmarkProgress> {
    return this.request<BenchmarkProgress>(`/api/v1/evaluation/runs/${runId}/cancel`, {
      method: "POST",
    });
  }

  deleteBenchmarkRun(runId: string): Promise<void> {
    return this.request<void>(`/api/v1/evaluation/runs/${runId}`, { method: "DELETE" });
  }

  getBenchmarkResults(
    runId: string,
    params?: {
      config_code?: string;
      category?: string;
      query_id?: string;
      limit?: number;
      offset?: number;
    }
  ): Promise<BenchmarkQueryResultsPage> {
    const sp = new URLSearchParams();
    if (params?.config_code) sp.set("config_code", params.config_code);
    if (params?.category) sp.set("category", params.category);
    if (params?.query_id) sp.set("query_id", params.query_id);
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.offset) sp.set("offset", String(params.offset));
    const qs = sp.toString();
    return this.request<BenchmarkQueryResultsPage>(
      `/api/v1/evaluation/runs/${runId}/results${qs ? `?${qs}` : ""}`
    );
  }

  compareBenchmarkRuns(runIds: string[], cutoffK = 5): Promise<BenchmarkCompareResponse> {
    return this.request<BenchmarkCompareResponse>("/api/v1/evaluation/runs/compare", {
      method: "POST",
      body: JSON.stringify({ run_ids: runIds, cutoff_k: cutoffK }),
    });
  }

  exportBenchmarkCsvText(runId: string): Promise<string> {
    return this.requestDownloadText(`/api/v1/evaluation/runs/${runId}/export/csv`);
  }

  exportBenchmarkJsonText(runId: string): Promise<string> {
    return this.requestDownloadText(`/api/v1/evaluation/runs/${runId}/export/json`);
  }

  async exportBenchmarkReportBlob(
    runId: string,
    format: "pdf" | "markdown",
    cutoffK = 5,
    compareRunIds?: string[]
  ): Promise<Blob> {
    const sp = new URLSearchParams({ format, cutoff_k: String(cutoffK) });
    if (compareRunIds && compareRunIds.length >= 2) {
      sp.set("compare_run_ids", compareRunIds.join(","));
    }
    const headers = new Headers();
    if (this.token) {
      headers.set("Authorization", `Bearer ${this.token}`);
    }
    const response = await fetch(
      `${this.baseUrl}/api/v1/evaluation/runs/${runId}/export/report?${sp.toString()}`,
      { headers }
    );
    if (!response.ok) {
      throw new ApiError(`Report export failed with HTTP ${response.status}`, response.status, "export_error");
    }
    return response.blob();
  }

  executeLiveSearchComparison(payload: {
    query: string;
    top_k?: 5 | 10;
    candidate_k?: number;
    rrf_k?: number;
    filters?: SearchFilters;
  }): Promise<LiveComparisonDetail> {
    return this.request<LiveComparisonDetail>("/api/v1/search/compare", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  listLiveSearchComparisons(limit = 30, offset = 0): Promise<LiveComparisonHistoryItem[]> {
    return this.request<LiveComparisonHistoryItem[]>(
      `/api/v1/search/compare?limit=${limit}&offset=${offset}`
    );
  }

  getLiveSearchComparison(comparisonId: string): Promise<LiveComparisonDetail> {
    return this.request<LiveComparisonDetail>(`/api/v1/search/compare/${comparisonId}`);
  }

  deleteLiveSearchComparison(comparisonId: string): Promise<void> {
    return this.request<void>(`/api/v1/search/compare/${comparisonId}`, { method: "DELETE" });
  }

  upsertLiveComparisonLabel(
    comparisonId: string,
    payload: {
      chunk_id: string;
      document_id: string;
      relevance_grade: number;
      notes?: string | null;
    }
  ): Promise<LiveComparisonDetail> {
    return this.request<LiveComparisonDetail>(`/api/v1/search/compare/${comparisonId}/labels`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  }

  deleteLiveComparisonLabel(comparisonId: string, chunkId: string): Promise<LiveComparisonDetail> {
    return this.request<LiveComparisonDetail>(
      `/api/v1/search/compare/${comparisonId}/labels/${chunkId}`,
      { method: "DELETE" }
    );
  }
}
