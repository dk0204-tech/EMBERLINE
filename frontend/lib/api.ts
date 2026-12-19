import {
  buildDiscoverParams,
  modelPagePath,
  type HubDetailResponse,
  type HubQuery,
  type HubSearchResponse,
} from './hub';
import {
  localModelPath,
  type LocalCatalogueResponse,
  type LocalModelDetailResponse,
  type LocalQuery,
} from './local-models';
import type {
  AudioModelsResponse,
  SpeechAudio,
  SpeechRequest,
  TranscriptionListResponse,
  TranscriptionResponse,
  TranscriptionSummary,
} from './audio';
import type {
  ApiErrorBody,
  ChatMessage,
  ContextMetadata,
  ConversationSummary,
  DocumentCoverage,
  DocumentIngestResult,
  DocumentPagesResult,
  DocumentSearchResult,
  DocumentSummary,
  GenerationMetadata,
  RemoteConversationDetail,
  GeneratedImage,
  ModelsResponse,
  OcrResult,
  ProviderStatus,
  PublicConfig,
  ResponseLength,
  ResponseMode,
  SourceRef,
  WebContextResponse,
  WebSearchDepth,
  WebSearchFreshness,
  WebSearchMode,
  WebSearchSummary,
  WebSource,
} from './types';

// Resolve the API base URL. Production defaults to the Render backend; development
// defaults to the local backend. An explicit NEXT_PUBLIC_API_BASE_URL always wins.
// Direct process.env member access is required so Next.js can statically inline
// these values into the client bundle at build time.
const explicitApiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
const isProductionBuild = process.env.NODE_ENV === 'production';
const defaultApiBaseUrl = isProductionBuild
  ? 'https://emberline-api.onrender.com'
  : 'http://localhost:8000';
export const API_BASE_URL = (explicitApiBaseUrl && explicitApiBaseUrl.trim() !== ''
  ? explicitApiBaseUrl
  : defaultApiBaseUrl
).trim().replace(/\/+$/, '');

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(message: string, code = 'request_failed', status = 0) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
  }
}

export async function apiRequest<T>(path: string, init?: RequestInit & { token?: string | null }): Promise<T> {
  const { token, headers, ...rest } = init ?? {};
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...rest,
      headers: {
        ...(headers ?? {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
  } catch (error) {
    if (error instanceof DOMException && (error.name === 'AbortError' || error.name === 'TimeoutError')) {
      throw new ApiError('The request was cancelled or timed out before the server responded.', 'timeout_error', 0);
    }
    throw new ApiError(
      'The API request could not be completed. This may be caused by a network failure, DNS issue, CORS rejection, or a Content Security Policy restriction.',
      'network_error',
      0,
    );
  }
  if (!response.ok) {
    let body: ApiErrorBody | null = null;
    try {
      body = (await response.json()) as ApiErrorBody;
    } catch {
      body = null;
    }
    throw new ApiError(
      body?.error?.message || `The request failed with status ${response.status}.`,
      body?.error?.code || 'request_failed',
      response.status,
    );
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const request = apiRequest;

export const api = {
  publicConfig: () => request<PublicConfig>('/api/v1/config/public'),
  models: (refresh = false) =>
    request<ModelsResponse>(`/api/v1/models${refresh ? '?refresh=true' : ''}`),
  discoverModels: (query: HubQuery) =>
    request<HubSearchResponse>(
      `/api/v1/models/discover?${new URLSearchParams(buildDiscoverParams(query)).toString()}`,
    ),
  discoverModel: (modelId: string) =>
    request<HubDetailResponse>(modelPagePath(modelId)),
  localModels: (query: LocalQuery = {}) => {
    const params = new URLSearchParams();
    if (query.q?.trim()) params.set('q', query.q.trim());
    if (query.architecture) params.set('architecture', query.architecture);
    if (query.quantization) params.set('quantization', query.quantization);
    if (query.compatibility) params.set('compatibility', query.compatibility);
    if (query.maxSizeMb) params.set('max_size_mb', String(query.maxSizeMb));
    if (query.sort) params.set('sort', query.sort);
    params.set('limit', String(query.limit ?? 12));
    return request<LocalCatalogueResponse>(`/api/v1/local-models?${params.toString()}`);
  },
  localModel: (modelId: string) =>
    request<LocalModelDetailResponse>(localModelPath(modelId)),
  ocr: (file: File, token?: string | null) => {
    const form = new FormData();
    form.append('file', file);
    return request<OcrResult>('/api/v1/ocr', { method: 'POST', body: form, token });
  },
  generateImage: (prompt: string, aspectRatio: string, token?: string | null) =>
    request<GeneratedImage>('/api/v1/images/generate', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Idempotency-Key': `img-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
      },
      body: JSON.stringify({ prompt, aspect_ratio: aspectRatio }),
      token,
    }),
  imageHistory: (token: string) => request<{ images: GeneratedImage[] }>('/api/v1/images/history', { token }),
  deleteImage: (id: string, token: string) =>
    request<void>(`/api/v1/images/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  providerHealth: (refresh = false) =>
    request<{ providers: Record<string, ProviderStatus>; fallback_enabled: boolean }>(
      `/api/v1/health/providers${refresh ? '?refresh=true' : ''}`,
    ),
  ingestDocument: (file: File, token: string) => {
    const form = new FormData();
    form.append('file', file);
    return request<DocumentIngestResult>('/api/v1/documents/ingest', {
      method: 'POST',
      body: form,
      token,
    });
  },
  documents: (token: string) => request<{ documents: DocumentSummary[] }>('/api/v1/documents', { token }),
  searchDocuments: (
    query: string,
    documentIds: string[],
    token: string,
    options?: { mode?: 'lexical' | 'semantic' | 'hybrid'; topK?: number },
  ) =>
    request<DocumentSearchResult>('/api/v1/documents/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query,
        document_ids: documentIds,
        ...(options?.mode ? { mode: options.mode } : {}),
        ...(options?.topK ? { top_k: options.topK } : {}),
      }),
      token,
    }),
  documentPages: (id: string, token: string) =>
    request<DocumentPagesResult>(`/api/v1/documents/${encodeURIComponent(id)}/pages`, { token }),
  deleteDocument: (id: string, token: string) =>
    request<void>(`/api/v1/documents/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  exportAccount: async (token: string): Promise<Blob> => {
    let response: Response;
    try {
      response = await fetch(`${API_BASE_URL}/api/v1/account/export`, {
        headers: { Authorization: `Bearer ${token}` },
      });
    } catch (error) {
      if (error instanceof DOMException && (error.name === 'AbortError' || error.name === 'TimeoutError')) {
        throw new ApiError('The export request was cancelled or timed out.', 'export_timeout', 0);
      }
      throw new ApiError(
        'The API request could not be completed. This may be caused by a network failure, DNS issue, CORS rejection, or a Content Security Policy restriction.',
        'network_error',
        0,
      );
    }
    if (!response.ok) {
      let message = `The export failed with status ${response.status}.`;
      try {
        const body = (await response.json()) as ApiErrorBody;
        message = body.error?.message || message;
      } catch {
        /* keep the default message */
      }
      throw new ApiError(message, 'export_failed', response.status);
    }
    return response.blob();
  },
  deletionStatus: (token: string) =>
    request<{ status: string; attempts?: number; error?: string | null }>('/api/v1/account/deletion', {
      token,
    }),
  deleteAccount: (token: string) =>
    request<{ status: string; attempts?: number; error?: string | null }>('/api/v1/account', {
      method: 'DELETE',
      token,
    }),
  conversations: (token: string) =>
    request<{ conversations: ConversationSummary[] }>('/api/v1/conversations', { token }),
  conversation: (id: string, token: string) =>
    request<RemoteConversationDetail>(`/api/v1/conversations/${id}`, { token }),
  createConversation: (token: string, title = 'New conversation', model?: string | null) =>
    request<ConversationSummary>('/api/v1/conversations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, model }),
      token,
    }),
  renameConversation: (id: string, title: string, token: string) =>
    request<ConversationSummary>(`/api/v1/conversations/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title }),
      token,
    }),
  deleteConversation: (id: string, token: string) =>
    request<void>(`/api/v1/conversations/${id}`, { method: 'DELETE', token }),
  stop: (requestId: string, token?: string | null) =>
    request<{ stopped: boolean }>('/api/v1/chat/stop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ request_id: requestId }),
      token,
    }),
  webContext: (
    payload: {
      query: string;
      mode: 'manual' | 'automatic';
      freshness?: WebSearchFreshness;
      depth?: WebSearchDepth;
      start_date?: string | null;
      end_date?: string | null;
      request_id?: string;
    },
    token?: string | null,
    signal?: AbortSignal,
  ) =>
    request<WebContextResponse>('/api/v1/chat/web-context', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      token,
      signal,
    }),
  audioModels: (task?: 'transcription' | 'speech', preference = 'balanced', cost = 'balanced') => {
    const params = new URLSearchParams();
    if (task) params.set('task', task);
    params.set('preference', preference);
    params.set('cost', cost);
    return request<AudioModelsResponse>(`/api/v1/audio/models?${params.toString()}`);
  },
  audioVoices: (model: string, token?: string | null, refresh = false) =>
    request<{ model: string; voices: import('./audio').AudioVoice[] }>(
      `/api/v1/audio/voices?model=${encodeURIComponent(model)}${refresh ? '&refresh=true' : ''}`,
      { token },
    ),
  transcribeAudio: (
    file: Blob,
    options: {
      filename?: string;
      model?: string | null;
      language?: string | null;
      prompt?: string | null;
      persist?: boolean;
    },
    token?: string | null,
  ) => {
    const form = new FormData();
    form.append('file', file, options.filename || 'recording.wav');
    if (options.model) form.append('model', options.model);
    if (options.language) form.append('language', options.language);
    if (options.prompt) form.append('prompt', options.prompt);
    form.append('persist', options.persist ? 'true' : 'false');
    return request<TranscriptionResponse>('/api/v1/audio/transcriptions', {
      method: 'POST',
      body: form,
      token,
    });
  },
  transcriptions: (token: string, limit = 20) =>
    request<TranscriptionListResponse>(`/api/v1/audio/transcriptions?limit=${limit}`, { token }),
  transcription: (id: string, token: string) =>
    request<TranscriptionSummary>(`/api/v1/audio/transcriptions/${encodeURIComponent(id)}`, {
      token,
    }),
  deleteTranscription: (id: string, token: string) =>
    request<void>(`/api/v1/audio/transcriptions/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      token,
    }),
  synthesizeSpeech: async (payload: SpeechRequest, token?: string | null): Promise<SpeechAudio> => {
    let response: Response;
    try {
      response = await fetch(`${API_BASE_URL}/api/v1/audio/speech`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(payload),
      });
    } catch (error) {
      if (error instanceof DOMException && (error.name === 'AbortError' || error.name === 'TimeoutError')) {
        throw new ApiError('The request was cancelled or timed out before the server responded.', 'timeout_error', 0);
      }
      throw new ApiError(
        'The API request could not be completed. This may be caused by a network failure, DNS issue, CORS rejection, or a Content Security Policy restriction.',
        'network_error',
        0,
      );
    }
    if (!response.ok) {
      let body: ApiErrorBody | null = null;
      try {
        body = (await response.json()) as ApiErrorBody;
      } catch {
        body = null;
      }
      throw new ApiError(
        body?.error?.message || `Speech generation failed with status ${response.status}.`,
        body?.error?.code || 'speech_failed',
        response.status,
      );
    }
    const duration = Number(response.headers.get('X-Audio-Duration-Ms'));
    return {
      blob: await response.blob(),
      mime: response.headers.get('Content-Type') || 'audio/wav',
      model: response.headers.get('X-Audio-Model') || payload.model || '',
      provider: response.headers.get('X-Audio-Provider') || '',
      durationMs: Number.isFinite(duration) && duration > 0 ? duration : undefined,
    };
  },
};

export interface StreamHandlers {
  onMeta?: (meta: {
    request_id: string;
    model: string;
    provider: string;
    provider_model?: string;
    identity?: string;
    task?: string;
    input_modalities?: string[];
    output_modality?: string;
    resolution_source?: string;
    plan?: string[];
    context?: ContextMetadata;
    generation?: GenerationMetadata;
    document_coverage?: DocumentCoverage;
    retrieval_scope?: string;
    collection_ids?: string[];
    response_mode?: string;
    response_length?: string;
    web_search?: WebSearchSummary | null;
  }) => void;
  onDelta: (text: string) => void;
  onDone: (data: {
    text: string;
    conversation_id?: string | null;
    model?: string;
    stopped?: boolean;
    provider?: string;
    provider_model?: string;
    identity?: string;
    duration_ms?: number;
    retry_status?: string;
    cancellation_status?: string;
    completion_status?: string;
    finish_reason?: string | null;
    incomplete?: boolean;
    output_truncated?: boolean;
    response_mode?: string;
    response_length?: string;
    web_search?: WebSearchSummary | null;
    confidentiality?: string;
  }) => void;
  onError: (error: ApiError) => void;
  onWarning?: (message: string) => void;
  onProvider?: (provider: { provider: string; model: string }) => void;
  onSources?: (
    sources: SourceRef[],
    retrieval: string,
    metadata?: Record<string, unknown>,
    scope?: string,
  ) => void;
  onResearch?: (data: { stage: string; [key: string]: unknown }) => void;
  onWebSources?: (sources: WebSource[], webSearch: WebSearchSummary | null) => void;
}

interface StreamOptions {
  messages: Pick<ChatMessage, 'role' | 'content' | 'images'>[];
  model?: string | null;
  conversationId?: string | null;
  requestId: string;
  token?: string | null;
  documentIds?: string[];
  projectId?: string | null;
  contextScope?: 'auto' | 'project' | 'collection' | 'global';
  collectionId?: string | null;
  useMemory?: boolean;
  allowFallback?: boolean;
  responseMode?: ResponseMode;
  responseLength?: ResponseLength;
  webSearch?: boolean;
  webSearchMode?: WebSearchMode | null;
  webSearchFreshness?: WebSearchFreshness;
  webSearchDepth?: WebSearchDepth;
  webSearchStartDate?: string | null;
  webSearchEndDate?: string | null;
  signal?: AbortSignal;
}

function toApiMessages(messages: StreamOptions['messages']) {
  // The backend applies a token-aware context plan and tells the user when
  // older turns are omitted. Do not silently drop turns here.
  return messages.map((message) => ({
    role: message.role,
    content: message.content,
    images: message.images?.map((image) => ({ mime: image.mime, data: image.data })) ?? [],
  }));
}

/** Parse one SSE block into an event name and JSON data. Exported for tests. */
export function parseSSEBlock(block: string): { event: string; data: Record<string, unknown> } | null {
  let event = 'message';
  const dataLines: string[] = [];
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
  }
  if (dataLines.length === 0) return null;
  try {
    return { event, data: JSON.parse(dataLines.join('\n')) as Record<string, unknown> };
  } catch {
    return null;
  }
}

export async function streamChat(options: StreamOptions, handlers: StreamHandlers): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/v1/chat/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        ...(options.token ? { Authorization: `Bearer ${options.token}` } : {}),
      },
      body: JSON.stringify({
        messages: toApiMessages(options.messages),
        model: options.model,
        conversation_id: options.conversationId,
        request_id: options.requestId,
        document_ids: options.documentIds ?? [],
        project_id: options.projectId ?? null,
        context_scope: options.contextScope ?? 'auto',
        collection_id: options.collectionId ?? null,
        use_memory: options.useMemory ?? true,
        allow_fallback: options.allowFallback ?? false,
        response_mode: options.responseMode ?? 'balanced',
        response_length: options.responseLength ?? 'standard',
        web_search: options.webSearch ?? false,
        web_search_mode: options.webSearchMode ?? null,
        web_search_freshness: options.webSearchFreshness ?? 'any',
        web_search_depth: options.webSearchDepth ?? 'standard',
        web_search_start_date: options.webSearchStartDate ?? null,
        web_search_end_date: options.webSearchEndDate ?? null,
      }),
      signal: options.signal,
    });
  } catch (error) {
    if ((error as Error).name === 'AbortError') return;
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      handlers.onError(new ApiError('The request was cancelled or timed out before the server responded.', 'timeout_error', 0));
      return;
    }
    handlers.onError(
      new ApiError(
        'The API request could not be completed. This may be caused by a network failure, DNS issue, CORS rejection, or a Content Security Policy restriction.',
        'network_error',
        0,
      ),
    );
    return;
  }

  if (!response.ok || !response.body) {
    let code = 'request_failed';
    let message = `The assistant request failed (${response.status}).`;
    try {
      const body = (await response.json()) as ApiErrorBody;
      code = body.error?.code || code;
      message = body.error?.message || message;
    } catch {
      /* keep the default message */
    }
    handlers.onError(new ApiError(message, code, response.status));
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finished = false;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf('\n\n');
        const parsed = parseSSEBlock(block);
        if (!parsed) continue;
        const { event, data } = parsed;
        if (event === 'meta') handlers.onMeta?.(data as never);
        else if (event === 'delta') handlers.onDelta(String(data.text ?? ''));
        else if (event === 'warning') handlers.onWarning?.(String(data.message ?? ''));
        else if (event === 'provider') handlers.onProvider?.(data as never);
        else if (event === 'sources')
          handlers.onSources?.(
            (data.sources as SourceRef[]) ?? [],
            String(data.retrieval ?? ''),
            (data.retrieval_metadata as Record<string, unknown>) ?? {},
            typeof data.retrieval_scope === 'string' ? data.retrieval_scope : undefined,
          );
        else if (event === 'research')
          handlers.onResearch?.(data as { stage: string; [key: string]: unknown });
        else if (event === 'web_sources')
          handlers.onWebSources?.(
            (data.sources as WebSource[]) ?? [],
            (data.web_search as WebSearchSummary) ?? null,
          );
        else if (event === 'error') {
          handlers.onError(
            new ApiError(String(data.message ?? 'The assistant failed.'), String(data.code ?? 'stream_error')),
          );
        } else if (event === 'done') {
          finished = true;
          handlers.onDone(data as never);
        }
      }
    }
    if (!finished) {
      handlers.onError(
        new ApiError('The connection ended before the answer was complete.', 'stream_interrupted'),
      );
    }
  } catch (error) {
    if ((error as Error).name !== 'AbortError') {
      handlers.onError(new ApiError('The answer stream was interrupted.', 'stream_interrupted'));
    }
  } finally {
    reader.releaseLock();
  }
}

export function dataUrl(image: { mime: string; image_base64?: string | null; image_url?: string | null }): string {
  if (image.image_url) return image.image_url;
  return image.image_base64 ? `data:${image.mime};base64,${image.image_base64}` : '';
}
