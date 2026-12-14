import { describe, expect, it } from 'vitest';
import { formatContext, modelSummary, verificationShort } from '@/lib/models';
import type { ModelInfo } from '@/lib/types';

function model(overrides: Partial<ModelInfo> = {}): ModelInfo {
  return {
    id: 'hf:org/Test-Model',
    label: 'Hugging Face · org/Test-Model',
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

describe('model selector metadata', () => {
  it('formats confirmed context lengths', () => {
    expect(formatContext(4096)).toBe('4k ctx');
    expect(formatContext(131_072)).toBe('131k ctx');
    expect(formatContext(1_048_576)).toBe('1M ctx');
    expect(formatContext(0)).toBeNull();
    expect(formatContext(null)).toBeNull();
  });

  it('uses the strongest verified state only', () => {
    expect(verificationShort(model())).toBe('verified');
    expect(verificationShort(model({ status: 'INFERENCE_VERIFIED' }))).toBe(
      'inference verified',
    );
    expect(verificationShort(model({ status: 'CONFIGURED_UNVERIFIED' }))).toBe(
      'unverified',
    );
    expect(verificationShort(model({ status: 'UNAVAILABLE' }))).toBe('unavailable');
    expect(
      verificationShort(
        model({ id: 'local:qwen', status: undefined, verification_status: undefined }),
      ),
    ).toBe('local runtime');
  });

  it('shows provider, mode, state, vision and context', () => {
    expect(
      modelSummary(model({ vision: true, status: 'INFERENCE_VERIFIED' })),
    ).toBe('huggingface · hosted · inference verified · vision · 32k ctx');
  });

  it('does not invent an execution mode for local Qwen', () => {
    const local = model({
      id: 'local:qwen2.5-0.5b-instruct',
      provider: 'browser-local',
      execution_mode: undefined,
      status: undefined,
      verification_status: undefined,
      context_window: 4096,
      vision: false,
    });
    expect(modelSummary(local)).toBe('browser-local · local runtime · 4k ctx');
  });
});
