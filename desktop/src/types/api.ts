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

export type AIMode = "local_only" | "cloud_only" | "hybrid";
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

export interface ProvidersStatusResponse {
  ollama: ProviderHealthItem;
  openai: ProviderHealthItem;
  ollama_models: string[];
}

export interface AISettingsResponse {
  ai_mode: AIMode;
  local_llm_model: string;
  cloud_llm_model: string;
  cloud_consent_granted: boolean;
  openai_key_configured: boolean;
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
  local_llm_model?: string;
  cloud_llm_model?: string;
  cloud_consent_granted?: boolean;
  chunk_size_tokens?: number;
  chunk_overlap_tokens?: number;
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
