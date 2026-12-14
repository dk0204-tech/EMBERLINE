import { describe, expect, it } from 'vitest';
import {
  BENCHMARK_KEY,
  latestThroughput,
  loadBenchmarks,
  mayAutoSelect,
  recommendModels,
  saveBenchmark,
  suggestTask,
  taskOption,
  toCapabilityProfile,
  type BenchmarkRecord,
} from '@/lib/orchestration';
import type { ModelInfo } from '@/lib/types';
import type { DeviceCapabilities } from '@/lib/local-inference/device';
import type { LocalInstall } from '@/lib/local-inference/inventory';

function model(partial: Partial<ModelInfo> & { id: string }): ModelInfo {
  return {
    label: partial.label ?? partial.id,
    provider: partial.provider ?? 'Test',
    vision: partial.vision ?? false,
    streaming: partial.streaming ?? true,
    context_window: partial.context_window ?? 0,
    max_output_tokens: partial.max_output_tokens ?? 0,
    image_types: partial.image_types ?? [],
    description: partial.description ?? '',
    free_tier: partial.free_tier ?? false,
    ...partial,
  };
}

const device: DeviceCapabilities = {
  webgpuAvailable: true,
  wasmAvailable: true,
  workerAvailable: true,
  deviceMemoryGb: 8,
  hardwareConcurrency: 8,
  storage: { usageBytes: 0, quotaBytes: 10_000_000_000, availableBytes: 8_000_000_000 },
  deviceClass: 'STANDARD',
  memoryBudgetBytes: 4_000_000_000,
  reasons: [],
  approximate: true,
};

const install: LocalInstall = {
  id: 'local:installed-model',
  repo: 'test/installed-model',
  displayName: 'Installed model',
  revision: 'test-revision',
  quantization: 'q4f16',
  architecture: 'qwen2',
  contextWindow: 32_000,
  maxNewTokens: 512,
  runtimeFormat: 'onnx',
  requiredFiles: [],
  artifacts: [],
  downloadBytes: 400_000_000,
  installedAt: 1,
  lastUsedAt: 0,
  lastDevice: null,
  compatibility: 'LOCAL_READY',
};

function baseOptions() {
  return {
    task: 'general' as const,
    executionPreference: 'balanced' as const,
    costPreference: 'balanced' as const,
    automaticSelection: false,
    currentModelId: null,
  };
}

describe('suggestTask (keyword heuristic only)', () => {
  it('suggests coding for code prompts', () => {
    expect(suggestTask('Write a function to sort a list')).toBe('coding');
  });

  it('suggests summarisation for summarise prompts', () => {
    expect(suggestTask('Summarize this long document')).toBe('summarisation');
  });

  it('suggests vision for image prompts', () => {
    expect(suggestTask('What is in this image?')).toBe('vision');
  });

  it('returns null for empty/generic prompts', () => {
    expect(suggestTask('   ')).toBeNull();
    expect(suggestTask('Hello')).toBeNull();
  });
});

describe('toCapabilityProfile', () => {
  it('keeps unknown context/pricing unknown', () => {
    const profile = toCapabilityProfile(model({ id: 'cloud-a' }));
    expect(profile.contextLimit).toBeNull();
    expect(profile.cost.perToken).toBeNull();
    expect(profile.verification).toBe('unknown');
  });

  it('maps INFERENCE_VERIFIED to runtime-verified', () => {
    const profile = toCapabilityProfile(
      model({ id: 'cloud-a', status: 'INFERENCE_VERIFIED', inference_verified: true }),
    );
    expect(profile.verification).toBe('runtime-verified');
  });

  it('marks installed local models as runtime-ready', () => {
    const profile = toCapabilityProfile(
      model({ id: 'local:installed-model', provider: 'local', status: 'LOCAL_READY' }),
      { installs: [install] },
    );
    expect(profile.execution).toBe('local');
    expect(profile.localReadiness).toBe('runtime-ready');
  });
});

describe('recommendModels hard filters', () => {
  it('excludes non-vision models from a vision task', () => {
    const models = [
      model({ id: 'text-only', vision: false, status: 'MODEL_VERIFIED' }),
      model({ id: 'vision-model', vision: true, status: 'MODEL_VERIFIED' }),
    ];
    const result = recommendModels(models, { ...baseOptions(), task: 'vision' });
    expect(result.recommended?.profile.id).toBe('vision-model');
    expect(result.excluded.map((item) => item.profile.id)).toContain('text-only');
  });

  it('excludes hosted models in local-only mode', () => {
    const models = [
      model({ id: 'cloud-a', status: 'MODEL_VERIFIED', context_window: 128_000 }),
      model({
        id: 'local:qwen2.5-0.5b-instruct',
        provider: 'local',
        status: 'LOCAL_READY',
        context_window: 32_000,
      }),
    ];
    const result = recommendModels(models, {
      ...baseOptions(),
      task: 'local-only',
      executionPreference: 'local-only',
      costPreference: 'local-only',
    });
    expect(result.recommended?.profile.id).toBe('local:qwen2.5-0.5b-instruct');
    expect(result.alternatives.map((item) => item.profile.id)).not.toContain('cloud-a');
  });

  it('excludes unavailable models', () => {
    const models = [
      model({ id: 'gone', status: 'UNAVAILABLE', verification_status: 'unavailable' }),
      model({ id: 'ok', status: 'MODEL_VERIFIED', context_window: 128_000 }),
    ];
    const result = recommendModels(models, baseOptions());
    expect(result.recommended?.profile.id).toBe('ok');
    expect(result.excluded[0]?.reason).toMatch(/unavailable/i);
  });

  it('excludes models whose known context is too small for the task', () => {
    const models = [
      model({ id: 'tiny-ctx', status: 'MODEL_VERIFIED', context_window: 4_000 }),
      model({ id: 'big-ctx', status: 'MODEL_VERIFIED', context_window: 128_000 }),
    ];
    const result = recommendModels(models, { ...baseOptions(), task: 'summarisation' });
    expect(result.recommended?.profile.id).toBe('big-ctx');
    expect(result.excluded.map((item) => item.profile.id)).toContain('tiny-ctx');
  });

  it('excludes uninstalled local inventory models', () => {
    const models = [
      model({
        id: 'local:not-installed',
        provider: 'local',
        status: 'LOCAL_READY',
        context_window: 32_000,
      }),
      model({ id: 'cloud-a', status: 'MODEL_VERIFIED', context_window: 128_000 }),
    ];
    const result = recommendModels(models, baseOptions());
    expect(result.recommended?.profile.id).toBe('cloud-a');
    expect(result.excluded.map((item) => item.profile.id)).toContain('local:not-installed');
  });
});

describe('recommendModels scoring', () => {
  it('prefers runtime-verified over provider-verified at equal capability', () => {
    const models = [
      model({ id: 'provider-a', status: 'MODEL_VERIFIED', context_window: 128_000 }),
      model({ id: 'runtime-a', status: 'INFERENCE_VERIFIED', inference_verified: true, context_window: 128_000 }),
    ];
    const result = recommendModels(models, baseOptions());
    expect(result.recommended?.profile.id).toBe('runtime-a'); // runtime-verified (1.0) > provider-verified (0.85)
    expect(result.recommended?.score).toBeGreaterThan(0);
    expect(result.recommended?.score).toBeLessThanOrEqual(1);
  });

  it('does not treat unknown price as free under lowest-cost preference', () => {
    const models = [
      model({
        id: 'unknown-price',
        status: 'MODEL_VERIFIED',
        context_window: 128_000,
        free_tier: false,
      }),
      model({
        id: 'free-tier',
        status: 'MODEL_VERIFIED',
        context_window: 128_000,
        free_tier: true,
      }),
    ];
    const result = recommendModels(models, {
      ...baseOptions(),
      costPreference: 'lowest',
    });
    expect(result.recommended?.profile.id).toBe('free-tier');
    expect(result.recommended?.limitations.join(' ')).not.toMatch(/free tier/i);
  });

  it('gives a deterministic tie-break by id', () => {
    const models = [
      model({ id: 'b-model', status: 'MODEL_VERIFIED', context_window: 128_000 }),
      model({ id: 'a-model', status: 'MODEL_VERIFIED', context_window: 128_000 }),
    ];
    const first = recommendModels(models, baseOptions());
    const second = recommendModels([...models].reverse(), baseOptions());
    expect(first.recommended?.profile.id).toBe(second.recommended?.profile.id);
  });

  it('explicit task selection overrides the heuristic suggestion', () => {
    expect(suggestTask('Write a function')).toBe('coding');
    const models = [
      model({ id: 'vision-model', vision: true, status: 'MODEL_VERIFIED', context_window: 128_000 }),
      model({ id: 'text-model', status: 'MODEL_VERIFIED', context_window: 128_000 }),
    ];
    const result = recommendModels(models, { ...baseOptions(), task: 'vision' });
    expect(result.task.id).toBe('vision');
    expect(result.recommended?.profile.id).toBe('vision-model');
  });

  it('keeps an installed local model eligible and labelled runtime-ready', () => {
    const models = [
      model({
        id: 'local:installed-model',
        provider: 'local',
        status: 'LOCAL_READY',
        context_window: 32_000,
      }),
    ];
    const result = recommendModels(models, {
      ...baseOptions(),
      task: 'local-only',
      executionPreference: 'local-only',
      installs: [install],
      device,
    });
    expect(result.recommended?.profile.id).toBe('local:installed-model');
    expect(result.recommended?.profile.localReadiness).toBe('runtime-ready');
    expect(result.recommended?.reasons.join(' ')).toMatch(/installed/i);
  });

  it('returns no recommendation when nothing is compatible, without throwing', () => {
    const result = recommendModels([], baseOptions());
    expect(result.recommended).toBeNull();
    expect(result.confidence).toBe('none');
  });
});

describe('mayAutoSelect guards', () => {
  const base = {
    automaticSelection: true,
    currentModelId: 'cloud-a',
    recommendedId: 'cloud-b',
    streaming: false,
    userManuallyChose: false,
  };

  it('allows hosted->hosted when explicitly opted in', () => {
    expect(mayAutoSelect(base)).toBe(true);
  });

  it('blocks when automatic selection is off (recommendation-only default)', () => {
    expect(mayAutoSelect({ ...base, automaticSelection: false })).toBe(false);
  });

  it('blocks while streaming', () => {
    expect(mayAutoSelect({ ...base, streaming: true })).toBe(false);
  });

  it('blocks local -> hosted switching', () => {
    expect(
      mayAutoSelect({ ...base, currentModelId: 'local:qwen2.5-0.5b-instruct' }),
    ).toBe(false);
  });

  it('blocks after a manual choice', () => {
    expect(mayAutoSelect({ ...base, userManuallyChose: true })).toBe(false);
  });

  it('blocks when already on the recommended model', () => {
    expect(mayAutoSelect({ ...base, recommendedId: 'cloud-a' })).toBe(false);
  });
});

describe('benchmark records (device-local, no user content)', () => {
  function fakeStorage() {
    const map = new Map<string, string>();
    return {
      getItem: (key: string) => map.get(key) ?? null,
      setItem: (key: string, value: string) => void map.set(key, value),
      removeItem: (key: string) => void map.delete(key),
      clear: () => map.clear(),
      key: () => null,
      length: 0,
    } as Storage;
  }

  const record: BenchmarkRecord = {
    modelId: 'local:qwen2.5-0.5b-instruct',
    task: 'general',
    timeToFirstTokenMs: 240,
    tokensPerSecond: 18,
    totalDurationMs: 1200,
    loadTimeMs: 3000,
    backend: 'webgpu',
    deviceClass: 'STANDARD',
    promptTokens: null,
    outputTokens: null,
    outputChars: 42,
    measuredAt: 1_700_000_000_000,
    probe: 'probe-greeting',
  };

  it('round-trips through storage without storing prompt text', () => {
    const store = fakeStorage();
    saveBenchmark(record, store);
    const loaded = loadBenchmarks(store);
    expect(loaded).toHaveLength(1);
    expect(loaded[0].tokensPerSecond).toBe(18);
    expect(store.getItem(BENCHMARK_KEY)).not.toContain('Reply with');
    expect(latestThroughput(loaded)).toEqual({
      'local:qwen2.5-0.5b-instruct': { tokensPerSecond: 18 },
    });
  });

  it('returns an empty list for malformed storage', () => {
    const store = fakeStorage();
    store.setItem(BENCHMARK_KEY, '{not json');
    expect(loadBenchmarks(store)).toEqual([]);
  });
});

it('image-generation task excludes all chat models from recommendation', () => {
    const models = [
      model({ id: 'text-model', vision: false, status: 'MODEL_VERIFIED', context_window: 128_000 }),
      model({ id: 'vision-model', vision: true, status: 'MODEL_VERIFIED', context_window: 128_000 }),
    ];
    const result = recommendModels(models, {
      ...baseOptions(),
      task: 'image-generation',
    });
    expect(result.recommended).toBeNull();
    expect(result.excluded.map((item) => item.profile.id)).toContain('text-model');
    expect(result.excluded.map((item) => item.profile.id)).toContain('vision-model'); // vision model also excluded for image generation
  });

describe('taskOption fallback', () => {
  it('falls back to general for unknown ids', () => {
    expect(taskOption('nonsense').id).toBe('general');
    expect(taskOption(null).id).toBe('general');
  });
});
