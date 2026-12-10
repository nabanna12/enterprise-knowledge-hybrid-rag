export type PageId =
  | "welcome"
  | "dashboard"
  | "sources"
  | "documents"
  | "preview"
  | "search"
  | "chat"
  | "history"
  | "settings";

export type AIMode = "local" | "cloud" | "server" | "auto" | "local_only" | "cloud_only" | "hybrid";
export type InferenceMode = "local" | "cloud" | "server" | "auto";
export type SearchMode = "hybrid" | "keyword" | "semantic";
export type ProviderPreference = "auto" | "local" | "cloud";

export interface ComponentStatus {
  status: "up" | "down" | "unavailable";
  detail: string | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app_name: string;
  environment: string;
  components: Record<string, ComponentStatus>;
}

export interface DetailedHealthResponse extends HealthResponse {
  ai_mode: string;
  embedding_model: string;
  embedding_dimension: number;
  openai_consent_granted: boolean;
  openai_key_configured: boolean;
}

export interface KnowledgeSource {
  id: string;
  organization_id: string;
  name: string;
  folder_path: string;
  is_enabled: boolean;
  is_paused: boolean;
  auto_sync: boolean;
  status: string;
  document_count: number;
  last_indexed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface IngestionJob {
  id: string;
  celery_task_id: string | null;
  job_type: string;
  status: string;
  total_files: number;
  processed_files: number;
  failed_files: number;
  retry_count: number;
  result_summary: Record<string, unknown>;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentItem {
  id: string;
  knowledge_source_id: string;
  file_name: string;
  file_path: string;
  file_extension: string;
  mime_type: string | null;
  file_size_bytes: number;
  file_hash: string;
  file_modified_at: string | null;
  page_count: number | null;
  title: string | null;
  author: string | null;
  extraction_status: string;
  error_message: string | null;
  indexed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  total: number;
  items: DocumentItem[];
}

export interface DocumentPagePreview {
  page_number: number;
  text: string;
  headings: string[];
  tables: string[];
  ocr_used: boolean;
}

export interface DocumentPreviewResponse {
  document_id: string;
  file_name: string;
  file_path: string;
  file_extension: string;
  extraction_status: string;
  page_count: number;
  title: string | null;
  author: string | null;
  ocr_used: boolean;
  warnings: string[];
  pages: DocumentPagePreview[];
}

export interface DocumentChunkItem {
  id: string;
  chunk_index: number;
  content: string;
  token_count: number;
  page_number: number | null;
  section_heading: string | null;
  has_embedding: boolean;
  embedding_model: string | null;
  embedding_dimension: number | null;
}

export interface SearchFilters {
  source_ids?: string[] | null;
  file_extensions?: string[] | null;
  date_from?: string | null;
  date_to?: string | null;
}

export interface SearchResultItem {
  chunk_id: string;
  document_id: string;
  source_id: string;
  file_name: string;
  file_path: string;
  file_extension: string;
  chunk_index: number;
  page_number: number | null;
  section_heading: string | null;
  content: string;
  excerpt: string;
  file_modified_at: string | null;
  keyword_score: number | null;
  keyword_rank: number | null;
  vector_score: number | null;
  vector_rank: number | null;
  rrf_score: number;
  rerank_score: number | null;
  final_score: number;
  matched_by: string[];
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  reranked: boolean;
  total_results: number;
  latency_ms: number;
  keyword_candidates: number;
  semantic_candidates: number;
  results: SearchResultItem[];
}

export interface CitationItem {
  id: string;
  reference_number: number | null;
  document_id: string | null;
  chunk_id: string | null;
  file_name_snapshot: string;
  file_path_snapshot: string;
  page_number: number | null;
  relevance_score: number | null;
  excerpt: string;
}

export interface ChatAskResponse {
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  query: string;
  answer: string;
  insufficient_evidence: boolean;
  grounding_reason: string;
  provider_name: string | null;
  model_name: string | null;
  ai_mode: string;
  route_reason: string;
  token_usage: Record<string, number>;
  latency_ms: number;
  citations: CitationItem[];
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | string;
  content: string;
  provider_name: string | null;
  model_name: string | null;
  token_usage: Record<string, number>;
  latency_ms: number | null;
  created_at: string;
  citations: CitationItem[];
}

export interface ConversationSummary {
  id: string;
  title: string;
  ai_mode: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail {
  id: string;
  title: string;
  ai_mode: string;
  created_at: string;
  updated_at: string;
  messages: MessageItem[];
}

export interface ProviderHealthItem {
  provider_name: string;
  available: boolean;
  model_name: string;
  detail: string;
}

export interface SecretStorageStatus {
  available: boolean;
  backend_name: string;
  detail: string;
}

export interface ProvidersStatusResponse {
  ollama: ProviderHealthItem;
  openai: ProviderHealthItem;
  groq?: ProviderHealthItem | null;
  remote_server?: ProviderHealthItem | null;
  ollama_models: string[];
}

export interface AISettingsResponse {
  ai_mode: AIMode;
  cloud_provider?: "groq" | "remote" | "openai";
  local_llm_model: string;
  cloud_llm_model: string;
  cloud_consent_granted: boolean;
  openai_key_configured: boolean;
  groq_base_url?: string;
  groq_model?: string;
  groq_enabled?: boolean;
  groq_key_configured?: boolean;
  groq_model_retired?: boolean;
  groq_model_available?: boolean | null;
  recommended_groq_model?: string | null;
  available_groq_models?: string[];
  secret_storage?: SecretStorageStatus | null;
  last_cloud_test?: {
    ok: boolean | null;
    detail: string | null;
    tested_at: string | null;
  } | null;
  remote_server_configured?: boolean;
  remote_https_enforced?: boolean;
  embedding_model: string;
  embedding_dimension: number;
  reranker_model: string;
  chunk_size_tokens: number;
  chunk_overlap_tokens: number;
  updated_at: string;
  providers: ProvidersStatusResponse;
}

export interface AISettingsUpdatePayload {
  ai_mode?: AIMode;
  cloud_provider?: "groq" | "remote" | "openai";
  local_llm_model?: string;
  cloud_llm_model?: string;
  groq_base_url?: string;
  groq_model?: string;
  groq_enabled?: boolean;
  cloud_consent_granted?: boolean;
  chunk_size_tokens?: number;
  chunk_overlap_tokens?: number;
}

export interface GroqApiKeyStatusResponse {
  configured: boolean;
  secret_storage: SecretStorageStatus;
  detail: string;
}

export interface CloudConnectionTestResponse {
  provider: string;
  ok: boolean;
  detail: string;
  model_count: number;
  configured_model_available: boolean;
  tested_at: string;
}

export interface CloudModelInfo {
  id: string;
  owned_by: string | null;
  context_window: number | null;
}

export interface CloudModelsListResponse {
  provider: string;
  models: CloudModelInfo[];
}

export interface LocalConnectionTestResponse {
  ok: boolean;
  model_name: string;
  detail: string;
  installed_models: string[];
}

export interface WatchedSourceItem {
  source_id: string;
  name: string;
  folder_path: string;
}

export interface MonitoringStatusResponse {
  running: boolean;
  dispatch_mode: string;
  debounce_seconds: number;
  watched_count: number;
  watched_sources: WatchedSourceItem[];
  pending_events: number;
  events_dispatched: number;
  last_event_at: string | null;
}

export interface ReconcileResponse {
  status: string;
  job_id: string | null;
  sources_reconciled: number;
  results: Array<Record<string, unknown>>;
}

export interface NativeDeviceCapabilities {
  os: string;
  arch: string;
  cpuCores: number;
  totalRamGb: number | null;
  availableRamGb: number | null;
  memoryLoadPercent: number | null;
}

export interface InstalledOllamaModel {
  name: string;
  size_gb: number;
  parameter_size: string | null;
  quantization_level: string | null;
  is_loaded: boolean;
}

export interface CapabilitiesResponse {
  os_name: string;
  architecture: string;
  cpu_cores: number;
  total_ram_gb: number | null;
  available_ram_gb: number | null;
  memory_load_percent: number | null;
  cpu_load_1m: number | null;
  gpu_available: boolean;
  gpu_name: string | null;
  gpu_vram_mb: number | null;
  acceleration_backend: string;
  ollama_installed: boolean;
  ollama_running: boolean;
  configured_model: string;
  configured_model_available: boolean;
  configured_model_loaded: boolean;
  configured_model_size_gb: number | null;
  estimated_required_ram_gb: number | null;
  local_suitable: boolean;
  suitability_reason: string;
  recommended_model: string;
  recommended_num_ctx: number;
  recommended_num_thread: number;
  installed_models: InstalledOllamaModel[];
  local_health: ProviderHealthItem;
  remote_health: ProviderHealthItem;
}

export interface InferenceDiagnosticsResponse {
  active_mode: InferenceMode;
  privacy_mode: "local_only" | "remote_permitted";
  remote_https_enforced: boolean;
  remote_payload_encryption_enabled: boolean;
  providers: Record<string, ProviderHealthItem>;
  circuit_breaker: Record<
    string,
    {
      state: string;
      consecutive_failures: number;
      cooldown_remaining_seconds: number;
      total_trips: number;
    }
  >;
  telemetry: {
    total_requests: number;
    timeout_count: number;
    fallback_count: number;
    failure_count: number;
    last_selected_mode: string | null;
    last_provider_used: string | null;
    last_model_name: string | null;
    averages: Record<string, number>;
    recent_events: Array<Record<string, unknown>>;
  };
  capabilities: CapabilitiesResponse;
}

export interface InferenceGeneratePayload {
  query: string;
  mode?: InferenceMode;
  stream?: boolean;
  allow_remote?: boolean;
  allow_local_fallback?: boolean;
  conversation_id?: string | null;
  retrieval_mode?: SearchMode;
  top_k?: number;
  filters?: SearchFilters;
  request_id?: string;
}

export interface InferenceGenerateResponse {
  request_id: string;
  status: "success" | "interrupted" | "failed";
  mode: InferenceMode;
  provider: "local" | "cloud" | "server" | "none";
  provider_name?: string | null;
  provider_label?: string;
  model: string | null;
  answer: string;
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  insufficient_evidence: boolean;
  grounding_reason: string;
  route_reason: string;
  fallback_used: boolean;
  fallback_notice: string | null;
  retrieval_ms: number;
  rerank_ms: number;
  load_duration_ms: number;
  first_token_ms: number;
  generation_time_ms: number;
  total_time_ms: number;
  token_usage: Record<string, number>;
  tokens_per_second: number;
  citations: CitationItem[];
}

export interface InferenceStreamMetaEvent {
  request_id: string;
  mode: InferenceMode;
  provider: "local" | "cloud" | "server" | "none";
  provider_name?: string | null;
  provider_label?: string;
  model: string | null;
  conversation_id: string;
  insufficient_evidence: boolean;
  grounding_reason: string;
  route_reason?: string;
  retrieval_ms: number;
  rerank_ms: number;
  fallback_used: boolean;
  fallback_notice: string | null;
}

export interface InferenceStreamDoneEvent {
  status: "success";
  request_id: string;
  provider: "local" | "cloud" | "server" | "none";
  provider_name?: string | null;
  provider_label?: string;
  model: string | null;
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  fallback_used?: boolean;
  fallback_notice?: string | null;
  retrieval_ms?: number;
  rerank_ms?: number;
  generation_time_ms: number;
  total_time_ms: number;
  tokens_per_second?: number;
}

export interface InferenceStreamInterruptedEvent {
  status: "interrupted";
  reason: string;
  message?: string;
  request_id: string;
  provider: string;
  model: string | null;
  partial_answer: string;
}

export interface InferenceStreamHandlers {
  onMeta?: (data: InferenceStreamMetaEvent) => void;
  onToken?: (text: string) => void;
  onCitations?: (citations: CitationItem[]) => void;
  onDone?: (data: InferenceStreamDoneEvent) => void;
  onInterrupted?: (data: InferenceStreamInterruptedEvent) => void;
  onError?: (message: string) => void;
}
