export type Role = 'user' | 'assistant';

export type ResponseMode = 'fast' | 'balanced' | 'deep';
export type ResponseLength = 'concise' | 'standard' | 'detailed';
export type WebSearchMode = 'off' | 'manual' | 'automatic';
export type WebSearchFreshness = 'any' | 'day' | 'week' | 'month' | 'year' | 'custom';
export type WebSearchDepth = 'quick' | 'standard' | 'deep';

export interface WebSource {
  id: string;
  title: string;
  url: string;
  domain: string;
  published_date?: string | null;
  retrieved_at?: string | null;
  description?: string;
  relevance?: number | null;
  used?: boolean;
  excluded_reason?: string | null;
  content_kind?: string;
  truncated?: boolean;
}

export interface WebSearchSummary {
  status?: string;
  mode?: string;
  depth?: string;
  freshness?: string;
  news?: boolean;
  provider?: string;
  queries?: string[];
  sources_used?: number;
  sources_total?: number;
  excluded_sources?: { id?: string; title?: string; url?: string; reason?: string }[];
  context_tokens?: number;
  context_chars?: number;
  usage?: Record<string, unknown>;
  error_code?: string | null;
  message?: string | null;
  cancelled?: boolean;
  configured?: boolean;
  active?: boolean;
  requested?: boolean;
  reason?: string;
  unavailable_reason?: string | null;
}

export interface WebSearchConfig {
  enabled: boolean;
  configured: boolean;
  available: boolean;
  provider: string;
  default_mode: WebSearchMode;
  max_results: number;
  max_extracted_sources: number;
  timeout_seconds: number;
  max_queries_per_request: number;
  max_content_tokens: number;
  monthly_credit_limit: number;
  freshness_options: WebSearchFreshness[];
  depths: WebSearchDepth[];
  modes: WebSearchMode[];
  free_tier: boolean;
  paid_fallback: boolean;
}

export interface WebContextResponse {
  status: string;
  mode: string;
  depth: string;
  freshness: string;
  news: boolean;
  provider: string;
  model: string;
  generation: string;
  queries: string[];
  sources: WebSource[];
  excluded_sources: { id?: string; title?: string; url?: string; reason?: string }[];
  context_text: string;
  context_tokens: number;
  context_chars: number;
  usage: Record<string, unknown>;
  error_code?: string | null;
  message?: string | null;
  limitation?: string | null;
}

export interface ImageAttachment {
  mime: string;
  data: string;
  url?: string;
  path?: string;
}

export interface SourceRef {
  document_id: string;
  filename: string;
  page: number;
  chunk_index?: number;
  retrieval?: string;
  score?: number;
  snippet?: string;
  collection?: string | null;
}

export interface ChatMessage {
  id: string;
  role: Role;
  content: string;
  images?: ImageAttachment[];
  model?: string;
  provider?: string;
  providerModel?: string;
  task?: string;
  durationMs?: number;
  sources?: SourceRef[];
  webSources?: WebSource[];
  webSearch?: WebSearchSummary | null;
  researchStage?: string;
  retrievalScope?: string;
  retrievalMetadata?: Record<string, unknown> | null;
  createdAt: number;
  error?: string;
  incomplete?: boolean;
  completionStatus?: string;
  finishReason?: string | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  updatedAt: string;
  model?: string | null;
  remote?: boolean;
  messageCount?: number;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ChatMessage[];
}

export interface RemoteAttachment {
  type?: string;
  mime?: string;
  path?: string;
  url?: string;
  document_id?: string;
  page?: number;
  chunk_index?: number;
  retrieval?: string;
  score?: number;
  snippet?: string;
  collection?: string | null;
  id?: string;
  title?: string;
  domain?: string;
  published_date?: string | null;
  retrieved_at?: string | null;
  description?: string;
  relevance?: number | null;
  used?: boolean;
  excluded_reason?: string | null;
}

export interface RemoteMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  model?: string | null;
  attachments?: RemoteAttachment[] | null;
  created_at?: string;
}

export interface RemoteConversationDetail extends ConversationSummary {
  messages: RemoteMessage[];
}

export interface GenerationMetadata {
  supported_modes: string[];
  supported_lengths: string[];
  default_mode: string;
  default_length: string;
  length_output_tokens: Record<string, number>;
  reasoning_supported: boolean;
  reasoning_control?: string | null;
  reasoning_format?: string | null;
  include_reasoning?: boolean | null;
  image_tokens_per_image?: number;
  context_window?: number;
  model_max_output_tokens?: number;
  max_profile_output_tokens?: number;
  temperature_supported?: boolean;
  top_p_supported?: boolean;
  local?: boolean;
  limitations?: string[];
}

export interface ContextMetadata {
  truncated: boolean;
  dropped: number;
  estimated_tokens: number;
  original_estimated_input_tokens?: number;
  final_estimated_input_tokens?: number;
  system_instruction_tokens?: number;
  custom_instruction_tokens?: number;
  document_context_tokens?: number;
  output_reservation_tokens?: number;
  context_window?: number;
  available_input_budget?: number;
  safety_margin_tokens?: number;
  dropped_historical_messages?: number;
  truncated_message_count?: number;
  current_user_input_modified?: boolean;
  omission_reason?: string | null;
  notice?: string | null;
  estimator?: string;
}

export interface DocumentCoverage {
  method?: string;
  complete?: boolean;
  indexed_sections?: number;
  processed_sections?: number;
  retrieved_passages?: number;
  documents?: number;
  batches?: number;
  summary_blocks?: number;
  notice?: string | null;
}

export interface ModelInfo {
  id: string;
  label: string;
  provider: string;
  vision: boolean;
  streaming: boolean;
  context_window: number;
  max_output_tokens: number;
  image_types: string[];
  description: string;
  free_tier: boolean;
  execution_mode?: string;
  configured?: boolean;
  provider_available?: boolean | null;
  verification_status?: string;
  verification_level?: string;
  model_verified?: boolean;
  inference_verified?: boolean;
  inference_verified_at?: string | null;
  status?: string;
  status_label?: string;
  status_reason?: string | null;
  provider_model_id?: string;
  hosted_provider?: string;
  identity?: string;
  curated?: boolean;
  legacy_ids?: string[];
  underlying_model?: string;
  remote_id?: string;
  preview?: boolean;
  document_context?: boolean;
  audio_input?: boolean;
  audio_transcription?: boolean;
  audio_generation?: boolean;
  image_generation?: boolean;
  structured_output?: boolean;
  input_modalities?: string[];
  output_modalities?: string[];
  text?: boolean;
  generation?: GenerationMetadata;
}

export interface ModelsResponse {
  models: ModelInfo[];
  default: string | null;
  default_vision: string | null;
  fallback_enabled?: boolean;
}

export interface ProviderStatus {
  configured: boolean;
  available: boolean;
  error: string | null;
  capabilities: string[];
  models: {
    id: string;
    remote_id: string;
    vision: boolean;
    model_verified?: boolean;
    verification_status?: string;
    execution_status?: string;
    status?: string;
    status_label?: string;
    inference_verified?: boolean;
    inference_verified_at?: string | null;
  }[];
  last_checked: string | null;
}

export interface PublicConfig {
  app_name: string;
  version: string;
  auth_enabled: boolean;
  guest_mode: boolean;
  persistence_enabled: boolean;
  image_generation_enabled: boolean;
  image_model?: string;
  image_model_label?: string;
  storage_enabled?: boolean;
  ocr_enabled: boolean;
  max_upload_mb: number;
  max_pdf_pages: number;
  web_search?: WebSearchConfig;
  product?: {
    name: string;
    creator: string;
    owner: string;
    description: string;
    tagline: string;
    core_capabilities?: string[];
  };
}

export interface OcrPage {
  page: number;
  text: string;
  method: string;
}

export interface OcrResult {
  text: string;
  pages: OcrPage[];
  engine: string;
  filename: string;
  mime: string;
  char_count: number;
  truncated: boolean;
}

export interface GeneratedImage {
  id: string;
  prompt: string;
  image_base64?: string | null;
  image_url?: string | null;
  stored?: boolean;
  mime: string;
  width: number;
  height: number;
  model: string;
  provider?: string;
  status?: string;
  created_at: string;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  mime: string;
  page_count: number;
  char_count: number;
  chunk_count: number;
  created_at: string;
  indexing_status?: string;
  indexing_error?: string | null;
  indexed_at?: string | null;
}

export interface DocumentIngestResult extends DocumentSummary {
  engine: string;
  truncated: boolean;
  duplicate?: boolean;
  text: string;
  pages: OcrPage[];
}

export interface DocumentHit {
  document_id: string;
  filename: string;
  page: number;
  chunk_index: number;
  content: string;
  score: number;
}

export interface DocumentSearchResult {
  hits: DocumentHit[];
  searched_documents: number;
  retrieval: string;
  retrieval_metadata?: Record<string, unknown>;
}

export interface DocumentPagesResult {
  document_id: string;
  filename: string;
  indexing_status: string;
  pages: OcrPage[];
  truncated: boolean;
}

export interface ApiErrorBody {
  error?: { code?: string; message?: string };
}

export interface SendPayload {
  content: string;
  images?: ImageAttachment[];
}
