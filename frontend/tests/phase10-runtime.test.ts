import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import {
  CURATED_MODEL_IDS,
  MODEL_IDENTITIES,
  displayModelName,
  incompatibilityReason,
  resolveCuratedIdentity,
  resolveModelAlias,
} from '@/lib/model-identity';
import {
  DK_DELTA_ID,
  DK_DELTA_MODEL_INFO,
  LOCAL_MODEL_ID,
  isLocalModelId,
  restoreModelId,
} from '@/lib/local-inference/model-config';
import { specForModelId } from '@/lib/local-inference/inventory';
import { modelOptionLabel, modelSummary } from '@/lib/models';
import { recommendModels, suggestTask } from '@/lib/orchestration';
import { errorCategory, isTransientProviderError, runtimePlan } from '@/lib/runtime';
import { useChat } from '@/hooks/useChat';
import type { ModelInfo } from '@/lib/types';

function model(overrides: Partial<ModelInfo> = {}): ModelInfo {
  return {
    id: 'hf:org/Test-Model',
    label: 'hf:org/Test-Model',
    provider: 'huggingface',
    vision: false,
    streaming: true,
    context_window: 32_000,
    max_output_tokens: 4_096,
    image_types: [],
    description: '',
    free_tier: false,
    execution_mode: 'hosted',
    status: 'MODEL_VERIFIED',
    verification_status: 'verified',
    ...overrides,
  };
}

function baseOptions() {
  return {
    task: 'general' as const,
    executionPreference: 'balanced' as const,
    costPreference: 'balanced' as const,
    automaticSelection: false,
    currentModelId: null,
  };
}

describe('Phase 10 model identity registry', () => {
  it('uses the exact four dk identities and spelling', () => {
    expect(CURATED_MODEL_IDS).toEqual(['dk_alpha', 'dk_beta', 'dk_gamma', 'dk_delta']);
    for (const identity of MODEL_IDENTITIES) {
      expect(identity.id).toMatch(/^dk_[a-z]+$/);
      expect(identity.id).not.toContain('detla');
    }
    expect(MODEL_IDENTITIES.map((item) => item.provider)).toEqual([
      'gemini',
      'groq',
      'groq',
      'browser-local',
    ]);
    expect(MODEL_IDENTITIES.map((item) => item.defaultUnderlyingModel)).toEqual([
      'gemini-3.8-flash',
      'openai/gpt-oss-120b',
      'qwen/qwen3.8-27b',
      'onnx-community/Qwen2.5-0.5B-Instruct',
    ]);
    expect(MODEL_IDENTITIES.map((item) => Boolean(item.preview))).toEqual([
      false,
      false,
      true,
      false,
    ]);
  });

  it('maps legacy stored ids to canonical identities', () => {
    expect(resolveCuratedIdentity('gemini-3.8-flash')).toBe('dk_alpha');
    expect(resolveCuratedIdentity('groq-text')).toBe('dk_beta');
    expect(resolveCuratedIdentity('groq-vision')).toBe('dk_gamma');
    expect(resolveCuratedIdentity('local:qwen2.5-0.5b-instruct')).toBe('dk_delta');
    expect(resolveCuratedIdentity('hf:org/Model')).toBeNull();
    expect(resolveCuratedIdentity('local:org/Installed')).toBeNull();
    expect(resolveCuratedIdentity('dk_detla')).toBeNull();
    expect(displayModelName('groq-text')).toBe('dk_beta');
    expect(displayModelName('retired-model')).toBe('retired-model');
  });

  it('restores legacy conversation models only when the current list resolves them', () => {
    const ids = ['dk_alpha', 'dk_beta', 'dk_gamma', 'dk_delta'];
    expect(resolveModelAlias('gemini-3.8-flash', ids)).toBe('dk_alpha');
    expect(resolveModelAlias('groq-vision', ids)).toBe('dk_gamma');
    expect(resolveModelAlias('local:qwen2.5-0.5b-instruct', ids)).toBe('dk_delta');
    expect(resolveModelAlias('retired-model', ids)).toBeNull();
    expect(restoreModelId('groq-text', [{ id: 'dk_beta' }])).toBe('dk_beta');
    expect(restoreModelId('retired-model', [{ id: 'dk_beta' }])).toBeNull();
    expect(
      restoreModelId('gemini-custom', [
        { id: 'dk_alpha', legacy_ids: ['gemini-3.8-flash', 'gemini-custom'] },
      ]),
    ).toBe('dk_alpha');
  });

  it('keeps curated labels concise and provider details available separately', () => {
    const alpha = model({
      id: 'dk_alpha',
      label: 'dk_alpha',
      provider: 'gemini',
      vision: true,
      underlying_model: 'gemini-3.8-flash',
    });
    expect(modelOptionLabel(alpha)).toBe('dk_alpha · vision · verified');
    expect(modelOptionLabel(alpha)).not.toContain('gemini');
    expect(modelSummary(alpha)).not.toContain('gemini');
    const gamma = model({
      id: 'dk_gamma',
      label: 'dk_gamma',
      provider: 'groq',
      vision: true,
      preview: true,
      underlying_model: 'qwen/qwen3.8-27b',
    });
    expect(modelOptionLabel(gamma)).toContain('preview');
    expect(modelSummary(gamma)).toContain('preview');
    const hf = model({ id: 'hf:org/Test', provider: 'huggingface' });
    expect(modelOptionLabel(hf)).toContain('huggingface');
  });
});

describe('Phase 10 local dk_delta integration', () => {
  it('resolves dk_delta to the verified local Qwen runtime', () => {
    expect(DK_DELTA_MODEL_INFO.id).toBe(DK_DELTA_ID);
    expect(DK_DELTA_MODEL_INFO.provider).toBe('browser-local');
    expect(isLocalModelId('dk_delta')).toBe(true);
    expect(isLocalModelId('local:qwen2.5-0.5b-instruct')).toBe(true);
    expect(isLocalModelId('local:org/Model')).toBe(true);
    expect(isLocalModelId('dk_beta')).toBe(false);
    expect(specForModelId('dk_delta')?.repo).toBe('onnx-community/Qwen2.5-0.5B-Instruct');
    expect(specForModelId(LOCAL_MODEL_ID)?.repo).toBe('onnx-community/Qwen2.5-0.5B-Instruct');
  });

  it('describes capability incompatibility instead of silently switching', () => {
    expect(
      incompatibilityReason(
        { id: 'dk_beta', vision: false, document_context: true },
        { hasImages: true },
      ),
    ).toContain('dk_alpha');
    expect(
      incompatibilityReason({ id: 'dk_alpha', vision: true }, { hasImages: true }),
    ).toBeNull();
    // Runtime metadata from the backend wins when an operator narrows capability.
    expect(
      incompatibilityReason({ id: 'dk_alpha', vision: false }, { hasImages: true }),
    ).toContain('cannot read images');
    expect(
      incompatibilityReason({ id: 'dk_delta', vision: false }, { hasDocuments: true }),
    ).toContain('document context');
    expect(incompatibilityReason({ id: 'dk_beta', vision: false }, { outputModality: 'image' })).toContain(
      'Image Studio',
    );
  });
});

describe('Phase 10 orchestration hard filters', () => {
  it('excludes text-only and local models from document tasks', () => {
    const models = [
      model({ id: 'dk_beta', provider: 'groq', document_context: true }),
      model({ id: 'dk_delta', provider: 'browser-local', execution_mode: 'browser-local', vision: false }),
    ];
    const result = recommendModels(models, { ...baseOptions(), task: 'document-qa' });
    expect(result.task.id).toBe('document-qa');
    expect(result.recommended?.profile.id).toBe('dk_beta');
    expect(result.excluded.map((entry) => entry.profile.id)).toContain('dk_delta');
  });

  it('never recommends a chat model for audio tasks', () => {
    const models = [model({ id: 'dk_alpha', provider: 'gemini', vision: true })];
    for (const task of ['audio-transcription', 'speech-generation'] as const) {
      const result = recommendModels(models, { ...baseOptions(), task });
      expect(result.recommended).toBeNull();
      expect(result.excluded).toHaveLength(1);
      expect(result.explanation).toMatch(/Audio workspace/);
    }
  });

  it('classifies translation and speech prompts transparently', () => {
    expect(suggestTask('Translate hello to French')).toBe('translation');
    expect(suggestTask('Transcribe this recording')).toBe('audio-transcription');
    expect(suggestTask('Read aloud this paragraph')).toBe('speech-generation');
  });

  it('normalizes error categories and transient fallback eligibility', () => {
    expect(errorCategory('provider_rate_limited')).toBe('rate_limit');
    expect(errorCategory('provider_auth_failed')).toBe('authentication');
    expect(errorCategory('model_not_multimodal')).toBe('capability_mismatch');
    expect(isTransientProviderError('provider_timeout')).toBe(true);
    expect(isTransientProviderError('provider_auth_failed')).toBe(false);
    expect(runtimePlan({ hasImages: true, hasDocuments: true })).toEqual([
      'verify_document_ownership',
      'retrieve_document_passages',
      'prepare_document_context',
      'validate_and_prepare_image_input',
      'validate_model_capability',
      'execute_selected_model',
      'normalize_response',
    ]);
  });
});

describe('Phase 10 automatic selection executes the selected model', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('sends the explicit model override for that request', async () => {
    const encoder = new TextEncoder();
    const seen: { model?: string } = {};
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      seen.model = (JSON.parse(String(init?.body ?? '{}')) as { model?: string }).model;
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            encoder.encode(
              'event: meta\ndata: {"request_id":"r1","model":"dk_gamma","provider":"groq","provider_model":"qwen/qwen3.8-27b","task":"vision"}\n\n' +
                'event: delta\ndata: {"text":"answer"}\n\n' +
                'event: done\ndata: {"text":"answer","conversation_id":null,"model":"dk_gamma","provider":"groq","provider_model":"qwen/qwen3.8-27b"}\n\n',
            ),
          );
          controller.close();
        },
      });
      return new Response(body, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      });
    });
    vi.stubGlobal('fetch', fetchMock);
    let exchangeModel: string | null | undefined;
    const { result } = renderHook(() =>
      useChat({
        model: 'dk_beta',
        conversationId: null,
        token: null,
        onExchange: (_messages, _id, meta) => {
          exchangeModel = meta?.model;
        },
      }),
    );
    await act(async () => {
      result.current.send('Describe this', undefined, [], 'dk_gamma');
    });
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(seen.model).toBe('dk_gamma');
    expect(result.current.messages.at(-1)?.model).toBe('dk_gamma');
    expect(result.current.messages.at(-1)?.providerModel).toBe('qwen/qwen3.8-27b');
    expect(exchangeModel).toBe('dk_gamma');
  });

  it('blocked local image request reports the incompatibility without a cloud call', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useChat({ model: 'dk_delta', conversationId: null, token: null }),
    );
    await act(async () => {
      result.current.send('What is this?', [{ mime: 'image/png', data: 'AAAA' }]);
    });
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.error).toContain('text-only');
  });
});
