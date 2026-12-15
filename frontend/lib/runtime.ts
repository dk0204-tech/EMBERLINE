/**
 * Frontend view of the unified multimodal runtime contract (Phase 10.1/10.2).
 * Pure typed helpers: no provider calls, no hidden fallback.
 */

import type { ModelInfo } from './types';
import { displayModelName } from './model-identity';

export type InputModality = 'text' | 'image' | 'document' | 'audio';
export type OutputModality = 'text' | 'audio' | 'image';

export interface RuntimeCapabilities {
  textInput: boolean;
  textOutput: boolean;
  imageInput: boolean;
  documentContext: boolean;
  audioInput: boolean;
  audioTranscription: boolean;
  audioGeneration: boolean;
  imageGeneration: boolean;
  streaming: boolean;
  local: boolean;
}

export interface RuntimeDiagnostics {
  requestId?: string;
  identity: string;
  provider: string;
  providerModel?: string;
  task?: string;
  inputModalities: InputModality[];
  outputModality: OutputModality;
  resolutionSource?: 'explicit' | 'default' | 'automatic';
  durationMs?: number;
  errorCategory?: string;
  retryStatus?: string;
  cancellationStatus?: string;
}

export type ErrorCategory =
  | 'authentication'
  | 'rate_limit'
  | 'timeout'
  | 'provider_unavailable'
  | 'capability_mismatch'
  | 'invalid_request'
  | 'content_filtered'
  | 'invalid_provider_response'
  | 'cancelled'
  | 'internal';

const TRANSIENT_CATEGORIES: ReadonlySet<string> = new Set([
  'provider_timeout',
  'hf_timeout',
  'provider_rate_limited',
  'provider_unavailable',
  'hf_stream_interrupted',
]);

export function errorCategory(code: string | null | undefined): ErrorCategory {
  if (!code) return 'internal';
  if (code === 'provider_auth_failed' || code === 'invalid_token' || code === 'auth_required') {
    return 'authentication';
  }
  if (code === 'provider_rate_limited' || code === 'rate_limited') return 'rate_limit';
  if (code.includes('timeout')) return 'timeout';
  if (
    code === 'model_not_multimodal' ||
    code === 'model_not_available' ||
    code === 'model_local_only' ||
    code === 'audio_model_unavailable' ||
    code.startsWith('unsupported_')
  ) {
    return 'capability_mismatch';
  }
  if (code === 'empty_response' || code === 'provider_error') return 'invalid_provider_response';
  if (code === 'cancelled' || code === 'client_disconnected') return 'cancelled';
  if (code === 'content_filtered') return 'content_filtered';
  if (code === 'provider_unavailable' || code.startsWith('image_')) return 'provider_unavailable';
  if (code.includes('invalid') || code.includes('too_large')) return 'invalid_request';
  return 'internal';
}

/** Only transient failures are eligible for the explicit opt-in fallback. */
export function isTransientProviderError(code: string | null | undefined): boolean {
  return Boolean(code && TRANSIENT_CATEGORIES.has(code));
}

export function capabilitiesOf(model: ModelInfo): RuntimeCapabilities {
  const textInput = (model as ModelInfo & { text?: boolean }).text !== false;
  return {
    textInput,
    textOutput: textInput,
    imageInput: Boolean(model.vision),
    documentContext:
      (model as ModelInfo & { document_context?: boolean }).document_context ??
      model.execution_mode !== 'browser-local',
    audioInput: Boolean((model as ModelInfo & { audio_input?: boolean }).audio_input),
    audioTranscription: Boolean(
      (model as ModelInfo & { audio_transcription?: boolean }).audio_transcription,
    ),
    audioGeneration: Boolean((model as ModelInfo & { audio_generation?: boolean }).audio_generation),
    imageGeneration: Boolean(
      (model as ModelInfo & { image_generation?: boolean }).image_generation,
    ),
    streaming: Boolean(model.streaming),
    local: model.execution_mode === 'browser-local' || model.id.startsWith('local:') || model.id === 'dk_delta',
  };
}

export function requestModalities(input: {
  hasImages?: boolean;
  hasDocuments?: boolean;
  hasAudio?: boolean;
  output?: OutputModality;
}): { inputs: InputModality[]; output: OutputModality } {
  const inputs: InputModality[] = ['text'];
  if (input.hasImages) inputs.push('image');
  if (input.hasDocuments) inputs.push('document');
  if (input.hasAudio) inputs.push('audio');
  return { inputs, output: input.output ?? 'text' };
}

export function runtimePlan(input: {
  hasImages?: boolean;
  hasDocuments?: boolean;
  output?: OutputModality;
}): string[] {
  const plan: string[] = [];
  if (input.hasDocuments) {
    plan.push('verify_document_ownership', 'retrieve_document_passages', 'prepare_document_context');
  }
  if (input.hasImages) plan.push('validate_and_prepare_image_input');
  plan.push('validate_model_capability', 'execute_selected_model', 'normalize_response');
  return plan;
}

export function describeDiagnostics(diagnostics: RuntimeDiagnostics): string {
  const parts = [
    displayModelName(diagnostics.identity),
    diagnostics.provider,
    diagnostics.providerModel,
  ].filter(Boolean);
  if (diagnostics.durationMs !== undefined) parts.push(`${diagnostics.durationMs} ms`);
  return parts.join(' · ');
}

/** Source category shown in recommendations and diagnostics. */
export function modelSource(model: Pick<ModelInfo, 'id' | 'provider' | 'execution_mode'>): string {
  if (model.provider === 'browser-local' || model.id.startsWith('local:')) return 'Local (this browser)';
  if (model.provider === 'huggingface' || model.id.startsWith('hf:')) return 'Discovered hosted';
  if (['dk_alpha', 'dk_beta', 'dk_gamma', 'dk_delta'].includes(model.id)) return 'Curated';
  return 'Hosted';
}
