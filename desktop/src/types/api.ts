export type PageId =
  | "welcome"
  | "dashboard"
  | "sources"
  | "documents"
  | "preview"
  | "search"
  | "search-comparison"
  | "evaluation"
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

// ---------------------------------------------------------------------------
// Retrieval Evaluation & Benchmarking Types
// ---------------------------------------------------------------------------

export type EvalQueryCategory =
  | "exact_keyword"
  | "semantic_paraphrased"
  | "technical"
  | "multi_concept"
  | "unanswerable";

export type BenchmarkConfigCode = "A" | "B" | "C" | "D";

export interface CorpusReadiness {
  indexed_document_count: number;
  indexed_chunk_count: number;
  embedded_chunk_count: number;
  sufficient_for_evaluation: boolean;
  warnings: string[];
}

export interface CandidateChunkItem {
  chunk_id: string;
  document_id: string;
  file_name: string;
  chunk_index: number;
  page_number: number | null;
  section_heading: string | null;
  excerpt: string;
  content?: string | null;
  matched_by: string[];
  existing_grade: number | null;
}

export interface SuggestedQueryItem {
  query_text: string;
  category: EvalQueryCategory;
  source_document_id: string;
  source_chunk_id: string;
  file_name: string;
  rationale: string;
  is_verified: boolean;
  requires_human_verification: boolean;
}

export interface SuggestQueriesResponse {
  suggestions: SuggestedQueryItem[];
  warnings: string[];
}

export interface EvalRelevanceLabel {
  id: string;
  query_id: string;
  document_id: string;
  chunk_id: string;
  relevance_grade: number;
  relevance_label_name: string;
  notes: string | null;
  verified_by: string;
  created_at: string;
  updated_at: string;
}

export interface EvalQueryItem {
  id: string;
  dataset_id: string;
  query_code: string;
  query_text: string;
  category: EvalQueryCategory;
  expected_document_ids: string[];
  relevance_labels: EvalRelevanceLabel[];
  notes: string | null;
  is_verified: boolean;
  is_unanswerable: boolean;
  approved_for_benchmark: boolean;
  source: "human" | "imported" | "suggested";
  created_at: string;
  updated_at: string;
}

export interface EvalDatasetValidation {
  dataset_id: string;
  dataset_version: number;
  total_queries: number;
  verified_queries: number;
  unverified_queries: number;
  queries_by_category: Record<string, number>;
  queries_missing_positive_labels: string[];
  ready_for_benchmark: boolean;
  warnings: string[];
}

export interface EvalDatasetSummary {
  id: string;
  name: string;
  description: string | null;
  version: number;
  query_count: number;
  verified_query_count: number;
  created_at: string;
  updated_at: string;
}

export interface EvalDatasetDetail {
  id: string;
  name: string;
  description: string | null;
  version: number;
  queries: EvalQueryItem[];
  validation: EvalDatasetValidation;
  created_at: string;
  updated_at: string;
}

export interface CutoffAggregateMetrics {
  k: number;
  eligible_queries: number;
  precision: number;
  recall: number;
  f1: number;
  mrr: number;
  map: number;
  ndcg: number;
  hit_rate: number;
  success_rate: number;
}

export interface LatencySummary {
  sample_count: number;
  mean_ms: number;
  median_ms: number;
  p95_ms: number;
  min_ms: number;
  max_ms: number;
}

export interface ConfigurationSummary {
  config_code: BenchmarkConfigCode;
  name: string;
  search_mode: string;
  use_reranker: boolean;
  description: string | null;
  total_queries: number;
  eligible_queries: number;
  unanswerable_queries: number;
  zero_relevant_queries: number;
  unanswerable_empty_retrieval_count: number;
  failed_queries: number;
  cutoff_metrics: Record<string, CutoffAggregateMetrics>;
  latency: LatencySummary;
  category_metrics: Record<string, Record<string, CutoffAggregateMetrics>>;
}

export interface BaselineComparisonDelta {
  baseline_name: string;
  metric_name: string;
  cutoff_k: number | null;
  baseline_value: number;
  candidate_value: number;
  absolute_diff: number;
  percentage_point_diff: number | null;
  relative_pct_change: number | null;
}

export interface PairedBootstrapCI {
  metric_name: string;
  cutoff_k: number;
  n_queries: number;
  n_bootstrap: number;
  mean_diff: number;
  ci_lower: number;
  ci_upper: number;
  statistically_significant: boolean;
}

export interface BenchmarkProgress {
  run_id: string;
  status: string;
  total_steps: number;
  completed_steps: number;
  percent_complete: number;
  current_config: string | null;
  current_query_code: string | null;
}

export interface BenchmarkRunListItem {
  id: string;
  dataset_id: string | null;
  dataset_name: string;
  dataset_version: number;
  status: string;
  selected_configs: string[];
  top_k: number;
  repetitions: number;
  total_queries: number;
  eligible_queries: number;
  unanswerable_queries: number;
  started_at: string;
  completed_at: string | null;
}

export interface BenchmarkRunsListResponse {
  total: number;
  items: BenchmarkRunListItem[];
}

export interface BenchmarkRunDetail {
  id: string;
  dataset_id: string | null;
  dataset_name: string;
  dataset_version: number;
  status: string;
  selected_configs: BenchmarkConfigCode[];
  config_snapshots: Record<string, Record<string, unknown>>;
  top_k: number;
  candidate_k: number;
  rrf_k: number;
  repetitions: number;
  warmup_enabled: boolean;
  warmup_latencies_ms: Record<string, number>;
  filters_snapshot: Record<string, unknown>;
  corpus_snapshot: Record<string, unknown>;
  embedding_model: string;
  embedding_dimension: number;
  reranker_model: string;
  app_version: string;
  database_index_info: Record<string, string>;
  total_queries: number;
  eligible_queries: number;
  unanswerable_queries: number;
  config_summaries: Record<string, ConfigurationSummary>;
  baseline_deltas: Record<string, BaselineComparisonDelta[]>;
  paired_confidence_intervals: Record<string, PairedBootstrapCI[]>;
  progress: BenchmarkProgress;
  errors: string[];
  notes: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface BenchmarkRetrievedHit {
  chunk_id: string;
  document_id: string;
  file_name: string;
  chunk_index: number;
  page_number: number | null;
  rank: number;
  score: number;
  keyword_score: number | null;
  vector_score: number | null;
  rrf_score: number;
  rerank_score: number | null;
  matched_by: string[];
  relevance_grade: number | null;
  excerpt: string;
}

export interface QueryCutoffMetrics {
  k: number;
  precision: number;
  recall: number;
  f1: number;
  reciprocal_rank: number;
  average_precision: number;
  ndcg: number;
  hit: number;
  success: number;
  relevant_retrieved_count: number;
  retrieved_count: number;
}

export interface BenchmarkQueryResult {
  id: string;
  run_id: string;
  query_id: string | null;
  query_code: string;
  query_text: string;
  category: string;
  config_code: BenchmarkConfigCode;
  status: string;
  error_message: string | null;
  latency_ms: number;
  repetition_latencies_ms: number[];
  eligible_for_ranking_metrics: boolean;
  is_unanswerable: boolean;
  total_relevant_count: number;
  deduplicated_retrieved_count: number;
  duplicate_retrieved_count: number;
  cutoffs: Record<string, QueryCutoffMetrics>;
  retrieved_hits: BenchmarkRetrievedHit[];
}

export interface BenchmarkQueryResultsPage {
  run_id: string;
  total: number;
  limit: number;
  offset: number;
  items: BenchmarkQueryResult[];
}

export interface HistoricalRunConfigPoint {
  run_id: string;
  dataset_name: string;
  dataset_version: number;
  started_at: string;
  config_code: BenchmarkConfigCode;
  config_name: string;
  eligible_queries: number;
  precision: number;
  recall: number;
  f1: number;
  mrr: number;
  map: number;
  ndcg: number;
  mean_latency_ms: number;
  median_latency_ms: number;
  p95_latency_ms: number;
}

export interface HistoricalRunDelta {
  config_code: BenchmarkConfigCode;
  baseline_run_id: string;
  target_run_id: string;
  precision_diff: number;
  recall_diff: number;
  f1_diff: number;
  mrr_diff: number;
  map_diff: number;
  ndcg_diff: number;
  mean_latency_ms_diff: number;
  p95_latency_ms_diff: number;
}

export interface BenchmarkCompareResponse {
  cutoff_k: number;
  runs: BenchmarkRunListItem[];
  points: HistoricalRunConfigPoint[];
  deltas: HistoricalRunDelta[];
}

export type ComparisonMethodKey = "keyword" | "semantic" | "hybrid";

export interface LiveComparisonHit {
  rank: number;
  chunk_id: string;
  document_id: string;
  source_id: string;
  file_name: string;
  file_path: string;
  file_extension: string;
  chunk_index: number;
  page_number: number | null;
  section_heading: string | null;
  excerpt: string;
  content: string;
  raw_score: number;
  score_type: string;
  keyword_score: number | null;
  vector_score: number | null;
  rrf_score: number | null;
  rerank_score: number | null;
  matched_by: string[];
  relevance_grade: number | null;
  relevance_label: string | null;
}

export interface LiveMethodEvalMetrics {
  cutoff_k: number;
  precision: number;
  recall: number;
  f1: number;
  mrr: number;
  ndcg: number;
  relevant_retrieved_count: number;
  total_positive_relevant: number;
}

export interface LiveComparisonMethodPanel {
  method: ComparisonMethodKey;
  display_name: string;
  algorithm_label: string;
  score_type: string;
  score_scale_note: string;
  reranked: boolean;
  latency_ms: number;
  retrieval_ms: number;
  rerank_ms: number;
  keyword_candidates: number;
  semantic_candidates: number;
  total_results: number;
  hits: LiveComparisonHit[];
  metrics_at_5: LiveMethodEvalMetrics | null;
  metrics_at_10: LiveMethodEvalMetrics | null;
}

export interface Top5SideBySideCell {
  chunk_id: string;
  document_id: string;
  file_name: string;
  chunk_index: number;
  raw_score: number;
  score_type: string;
  relevance_grade: number | null;
  relevance_label: string | null;
  excerpt: string;
}

export interface Top5SideBySideRow {
  rank: number;
  keyword: Top5SideBySideCell | null;
  semantic: Top5SideBySideCell | null;
  hybrid: Top5SideBySideCell | null;
}

export interface UniqueComparisonCandidate {
  chunk_id: string;
  document_id: string;
  file_name: string;
  chunk_index: number;
  page_number: number | null;
  section_heading: string | null;
  excerpt: string;
  content: string;
  keyword_rank: number | null;
  semantic_rank: number | null;
  hybrid_rank: number | null;
  relevance_grade: number | null;
  relevance_label: string | null;
  notes: string | null;
}

export interface RelevantChunkRankPoint {
  chunk_id: string;
  document_id: string;
  file_name: string;
  chunk_index: number;
  relevance_grade: number;
  relevance_label: string;
  excerpt: string;
  keyword_rank: number | null;
  semantic_rank: number | null;
  hybrid_rank: number | null;
}

export interface LiveComparisonEvaluationSummary {
  evaluation_sufficient: boolean;
  sufficiency_reason: string;
  coverage_warning: string | null;
  labeled_chunks_count: number;
  positive_relevant_count: number;
  total_unique_top5_chunks: number;
  labeled_top5_chunks: number;
  best_method: ComparisonMethodKey | null;
  is_tie: boolean;
  tied_methods: ComparisonMethodKey[];
  winner_summary: string | null;
}

export interface LiveComparisonDetail {
  id: string;
  query_text: string;
  top_k: number;
  candidate_k: number;
  rrf_k: number;
  filters_snapshot: Record<string, unknown>;
  corpus_snapshot: Record<string, unknown>;
  created_at: string;
  methods: Record<ComparisonMethodKey, LiveComparisonMethodPanel>;
  top5_table: Top5SideBySideRow[];
  unique_candidates: UniqueComparisonCandidate[];
  relevant_rank_positions: RelevantChunkRankPoint[];
  evaluation: LiveComparisonEvaluationSummary;
}

export interface LiveComparisonHistoryItem {
  id: string;
  query_text: string;
  top_k: number;
  created_at: string;
  keyword_latency_ms: number;
  semantic_latency_ms: number;
  hybrid_latency_ms: number;
  keyword_results: number;
  semantic_results: number;
  hybrid_results: number;
  labeled_chunks_count: number;
  positive_relevant_count: number;
  evaluation_sufficient: boolean;
  best_method: ComparisonMethodKey | null;
  is_tie: boolean;
}
