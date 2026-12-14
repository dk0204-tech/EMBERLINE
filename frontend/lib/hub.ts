/** Types and helpers for the Hugging Face Model Hub. */

export interface HubProvider {
  name: string;
  status: string;
  provider_model_id: string | null;
  task: string | null;
  context_length: number | null;
  max_completion_tokens: number | null;
  pricing: Record<string, number> | null;
  supported_parameters: string[];
  supports_tools: boolean | null;
  is_free: boolean | null;
}

export type Compatibility =
  | 'HOSTED READY'
  | 'LOCAL CANDIDATE'
  | 'DISCOVERABLE'
  | 'UNSUPPORTED'
  | 'GATED'
  | 'UNKNOWN';

export type ModelLifecycle =
  | 'DISCOVERED'
  | 'HOSTED_READY'
  | 'LOCAL_CANDIDATE'
  | 'CONFIGURATION_REQUIRED'
  | 'CONFIGURED_UNVERIFIED'
  | 'MODEL_VERIFIED'
  | 'INFERENCE_VERIFIED'
  | 'UNAVAILABLE';

export interface InferenceAttempt {
  model_id: string;
  repo_id: string | null;
  provider: string;
  provider_model_id: string;
  checked_at: string;
  status: string;
  response_status: number | null;
  duration_ms: number | null;
  error_code: string | null;
}

export interface ModelStatus {
  state: ModelLifecycle;
  label: string;
  reasons: string[];
  readiness: {
    discovery_confirmed: boolean;
    provider_mapping_confirmed: boolean;
    provider_connectivity_confirmed: boolean | null;
    model_id_confirmed: boolean;
    hosted_execution_configured: boolean;
    inference_tested: boolean;
  };
  timestamps: {
    provider_mapping_checked_at: string | null;
    provider_connectivity_checked_at: string | null;
    model_verified_at: string | null;
    inference_verified_at: string | null;
  };
  last_inference_attempt: InferenceAttempt | null;
}

export interface HubExecution {
  state: ModelLifecycle;
  label: string;
  executable: boolean;
  inference_verified: boolean;
}

export interface HubModel {
  id: string;
  author: string;
  task: string | null;
  library: string | null;
  licence: string | null;
  gated: boolean;
  downloads: number | null;
  likes: number | null;
  trending_score: number | null;
  created_at: string | null;
  last_modified: string | null;
  parameters: number | null;
  revision: string | null;
  tags: string[];
  repository_url: string;
  providers: HubProvider[];
  provider_count: number;
  hosted_available: boolean;
  hosted_ready: boolean;
  local_candidate: boolean;
  licence_supported: boolean;
  compatibility: Compatibility;
  description?: string | null;
  config?: Record<string, unknown>;
  files?: string[];
  file_count?: number;
  used_storage?: number | null;
  execution?: HubExecution;
}

export interface HubSearchResponse {
  items: HubModel[];
  next_cursor: string | null;
  page_size: number;
  total: number | null;
  sort: string;
  filters: Record<string, string | null>;
  cached: boolean;
  cache_ttl_seconds: number;
}

export interface HubConfiguration {
  allowlist_entry: string;
  optional_pinned_entry: string | null;
  env: string;
  note: string;
}

export interface HubActivation {
  executable: boolean;
  mode: 'hosted' | 'allowlist_required' | 'local_candidate' | 'gated' | 'unsupported';
  model_id: string | null;
  message: string;
  status?: ModelStatus;
  configuration?: HubConfiguration | null;
}

export interface HubDetailResponse {
  model: HubModel;
  repository_url: string;
  executable: boolean;
  activation: HubActivation;
  status?: ModelStatus;
  cached: boolean;
}

export interface HubCardItem {
  id: string;
  author: string;
  task: string | null;
  licence: string | null;
  downloads: number | null;
  likes: number | null;
  compatibility: Compatibility;
  repository_url: string;
  hosted_available?: boolean;
  provider_count?: number;
  parameters?: number | null;
  execution?: HubExecution;
}

export interface HubQuery {
  q?: string;
  task?: string;
  author?: string;
  provider?: string;
  library?: string;
  licence?: string;
  sort?: string;
  limit?: number;
  cursor?: string | null;
  minParameters?: number;
  maxParameters?: number;
}

export const HUB_SORTS = [
  { value: 'downloads', label: 'Most downloaded' },
  { value: 'likes', label: 'Most liked' },
  { value: 'trending', label: 'Trending' },
  { value: 'last_modified', label: 'Recently updated' },
  { value: 'created', label: 'Recently created' },
] as const;

export const HUB_TASKS = [
  { value: 'text-generation', label: 'Text generation' },
  { value: 'text2text-generation', label: 'Text to text' },
  { value: 'image-text-to-text', label: 'Image to text' },
  { value: 'conversational', label: 'Conversational' },
  { value: 'automatic-speech-recognition', label: 'Speech recognition' },
  { value: 'text-to-image', label: 'Text to image' },
  { value: 'text-to-video', label: 'Text to video' },
  { value: 'feature-extraction', label: 'Embeddings' },
  { value: 'sentence-similarity', label: 'Sentence similarity' },
  { value: 'text-classification', label: 'Text classification' },
] as const;

export const HUB_LIBRARIES = [
  'transformers',
  'diffusers',
  'sentence-transformers',
  'gguf',
  'onnx',
  'timm',
  'peft',
] as const;

export const HUB_PROVIDERS = [
  'all',
  'together',
  'fireworks-ai',
  'deepinfra',
  'novita',
  'cerebras',
  'groq',
  'hf-inference',
  'nebius',
  'scaleway',
  'featherless-ai',
  'hyperbolic',
  'nscale',
  'replicate',
  'fal-ai',
] as const;

export const HUB_PARAMETER_RANGES = [
  { value: '', label: 'Any size', min: undefined, max: undefined },
  { value: 'to-1b', label: 'Up to 1B', min: undefined, max: 1_000_000_000 },
  { value: '1b-4b', label: '1B – 4B', min: 1_000_000_000, max: 4_000_000_000 },
  { value: '4b-10b', label: '4B – 10B', min: 4_000_000_000, max: 10_000_000_000 },
  { value: '10b-50b', label: '10B – 50B', min: 10_000_000_000, max: 50_000_000_000 },
  { value: 'from-50b', label: '50B and above', min: 50_000_000_000, max: undefined },
] as const;

export const HUB_LICENCES = [
  'apache-2.0',
  'mit',
  'llama3.3',
  'llama3.1',
  'gemma',
  'cc-by-4.0',
  'cc-by-nc-4.0',
  'openrail',
] as const;

const TONES: Record<Compatibility, string> = {
  'HOSTED READY': 'ready',
  'LOCAL CANDIDATE': 'local',
  DISCOVERABLE: 'discoverable',
  UNSUPPORTED: 'unsupported',
  GATED: 'gated',
  UNKNOWN: 'unknown',
};

export function compatibilityTone(label: string): string {
  return TONES[label as Compatibility] ?? 'unknown';
}

/** Human count without inventing a value. */
export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'Unknown';
  if (value < 1000) return String(value);
  if (value < 1_000_000) {
    const k = value / 1000;
    return `${k >= 10 ? Math.round(k) : k.toFixed(1).replace(/\.0$/, '')}k`;
  }
  if (value < 1_000_000_000) {
    const m = value / 1_000_000;
    return `${m >= 10 ? Math.round(m) : m.toFixed(1).replace(/\.0$/, '')}M`;
  }
  const b = value / 1_000_000_000;
  return `${b >= 10 ? Math.round(b) : b.toFixed(1).replace(/\.0$/, '')}B`;
}

/** Parameter count, e.g. 500M or 7.6B. */
export function formatParameters(value: number | null | undefined): string | null {
  if (value === null || value === undefined || value <= 0) return null;
  return formatCount(value);
}

export function formatDate(value: string | null | undefined): string | null {
  if (!value || value.length < 10) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return value.slice(0, 10);
}

export function buildDiscoverParams(query: HubQuery): Record<string, string> {
  const params: Record<string, string> = {
    limit: String(Math.min(Math.max(query.limit ?? 20, 1), 50)),
  };
  const q = query.q?.trim();
  if (q) params.q = q;
  if (query.task) params.task = query.task;
  if (query.author) params.author = query.author;
  if (query.provider) params.provider = query.provider;
  if (query.library) params.library = query.library;
  if (query.licence) params.license = query.licence;
  if (query.minParameters !== undefined) params.min_parameters = String(query.minParameters);
  if (query.maxParameters !== undefined) params.max_parameters = String(query.maxParameters);
  if (query.sort) params.sort = query.sort;
  if (query.cursor) params.cursor = query.cursor;
  return params;
}

export function modelPagePath(modelId: string): string {
  return `/api/v1/models/discover/${modelId
    .split('/')
    .map((part) => encodeURIComponent(part))
    .join('/')}`;
}

/** Saved models are device-local summaries. They never become executable. */
export interface SavedHubModel {
  id: string;
  author: string;
  task: string | null;
  licence: string | null;
  downloads: number | null;
  likes: number | null;
  compatibility: Compatibility;
  repository_url: string;
  hosted_available?: boolean;
  provider_count?: number;
  parameters?: number | null;
  execution?: HubExecution;
  savedAt: number;
}

export const SAVED_HUB_KEY = 'emberline.hub.saved.v1';
export const MAX_SAVED_HUB_MODELS = 60;

function storageOf(storage?: Storage): Storage | null {
  if (storage) return storage;
  if (typeof window === 'undefined') return null;
  return window.localStorage;
}

export function loadSavedModels(storage?: Storage): SavedHubModel[] {
  const store = storageOf(storage);
  if (!store) return [];
  try {
    const parsed = JSON.parse(store.getItem(SAVED_HUB_KEY) || '[]') as SavedHubModel[];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item) =>
          item &&
          typeof item.id === 'string' &&
          typeof item.author === 'string' &&
          typeof item.compatibility === 'string',
      )
      .slice(0, MAX_SAVED_HUB_MODELS);
  } catch {
    return [];
  }
}

export function saveSavedModels(models: SavedHubModel[], storage?: Storage): void {
  const store = storageOf(storage);
  if (!store) return;
  try {
    store.setItem(SAVED_HUB_KEY, JSON.stringify(models.slice(0, MAX_SAVED_HUB_MODELS)));
  } catch {
    /* storage may be full or blocked; the page keeps working in memory */
  }
}

export function toSavedModel(model: HubCardItem): SavedHubModel {
  return {
    id: model.id,
    author: model.author,
    task: model.task,
    licence: model.licence,
    downloads: model.downloads,
    likes: model.likes,
    compatibility: model.compatibility,
    repository_url: model.repository_url,
    hosted_available: model.hosted_available,
    provider_count: model.provider_count,
    parameters: model.parameters,
    execution: model.execution,
    savedAt: Date.now(),
  };
}

export function toggleSavedModel(
  models: SavedHubModel[],
  model: HubCardItem,
): SavedHubModel[] {
  if (models.some((item) => item.id === model.id)) {
    return models.filter((item) => item.id !== model.id);
  }
  return [toSavedModel(model), ...models].slice(0, MAX_SAVED_HUB_MODELS);
}
