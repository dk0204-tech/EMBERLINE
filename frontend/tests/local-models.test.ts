import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  assessModelFit,
  classifyDevice,
  detectDeviceCapabilities,
  estimateRequiredMemory,
  type DeviceCapabilities,
} from '@/lib/local-inference/device';
import {
  LOCAL_INSTALLS_KEY,
  loadInstalls,
  removeInstall,
  removeModelCache,
  saveInstalls,
  specForModelId,
  touchInstall,
  unregisteredArtifacts,
  upsertInstall,
  validInstall,
  type LocalInstall,
} from '@/lib/local-inference/inventory';
import {
  buildInstallRecord,
  installLocalModel,
  planInstall,
} from '@/lib/local-inference/installer';
import {
  buildLocalSpec,
  formatBytes,
  type LocalCatalogueModel,
  type LocalQuantization,
} from '@/lib/local-models';
import { LOCAL_MODEL_ID } from '@/lib/local-inference/model-config';

const SHA = 'a'.repeat(40);

class MemoryStorage implements Storage {
  private data = new Map<string, string>();
  get length() {
    return this.data.size;
  }
  clear() {
    this.data.clear();
  }
  getItem(key: string) {
    return this.data.get(key) ?? null;
  }
  key(index: number) {
    return [...this.data.keys()][index] ?? null;
  }
  removeItem(key: string) {
    this.data.delete(key);
  }
  setItem(key: string, value: string) {
    this.data.set(key, value);
  }
}

function useMemoryStorage(): void {
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: new MemoryStorage(),
  });
}

function capabilities(overrides: Partial<DeviceCapabilities> = {}): DeviceCapabilities {
  return {
    webgpuAvailable: false,
    wasmAvailable: true,
    workerAvailable: true,
    deviceMemoryGb: 8,
    hardwareConcurrency: 8,
    storage: { usageBytes: 100_000_000, quotaBytes: 10_000_000_000, availableBytes: 9_900_000_000 },
    deviceClass: 'STANDARD',
    memoryBudgetBytes: 4_000_000_000,
    reasons: [],
    approximate: true,
    ...overrides,
  };
}

function quantization(): LocalQuantization {
  return {
    name: 'q4',
    file: 'onnx/model_q4.onnx',
    size_bytes: 300_000_000,
    download_bytes: 310_000_000,
    runtime_dtype: 'q4',
  };
}

function model(overrides: Partial<LocalCatalogueModel> = {}): LocalCatalogueModel {
  return {
    id: 'org/Tiny-ONNX',
    author: 'org',
    repository_url: 'https://huggingface.co/org/Tiny-ONNX',
    downloads: 10,
    likes: 1,
    last_modified: '2026-01-01T00:00:00.000Z',
    licence: 'apache-2.0',
    parameters: 500_000_000,
    gated: false,
    task: 'text-generation',
    revision: SHA,
    revision_short: SHA.slice(0, 12),
    architecture: 'Qwen2ForCausalLM',
    model_type: 'qwen2',
    context_length: 32768,
    quantizations: [quantization()],
    download_bytes: 310_000_000,
    required_files: [
      { path: 'config.json', size_bytes: 1_000 },
      { path: 'tokenizer.json', size_bytes: 5_000 },
      { path: 'tokenizer_config.json', size_bytes: 500 },
    ],
    artifacts: [{ path: 'onnx/model_q4.onnx', size_bytes: 300_000_000 }],
    custom_code_required: false,
    compatibility: 'LOCAL_READY',
    installable: true,
    reasons: ['Verified.'],
    warnings: [],
    ...overrides,
  };
}

function install(overrides: Partial<LocalInstall> = {}): LocalInstall {
  return {
    id: 'local:org/Tiny-ONNX',
    repo: 'org/Tiny-ONNX',
    displayName: 'Tiny-ONNX',
    revision: SHA,
    quantization: 'q4',
    architecture: 'Qwen2ForCausalLM',
    contextWindow: 32768,
    maxNewTokens: 256,
    runtimeFormat: 'onnx',
    requiredFiles: ['config.json', 'tokenizer.json'],
    artifacts: [{ path: 'onnx/model_q4.onnx', size_bytes: 300_000_000 }],
    downloadBytes: 310_000_000,
    installedAt: 1_700_000_000_000,
    lastUsedAt: 1_700_000_000_000,
    lastDevice: 'wasm',
    compatibility: 'LOCAL_READY',
    ...overrides,
  };
}

describe('local device assessment', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('requires a real WebGPU adapter, not only navigator.gpu', async () => {
    vi.stubGlobal('Worker', class {});
    Object.defineProperty(navigator, 'gpu', {
      configurable: true,
      value: { requestAdapter: async () => null },
    });
    const found = await detectDeviceCapabilities();
    expect(found.webgpuAvailable).toBe(false);
    expect(found.wasmAvailable).toBe(true);
    expect(found.reasons.join(' ')).toContain('WASM');
  });

  it('detects an available adapter', async () => {
    vi.stubGlobal('Worker', class {});
    Object.defineProperty(navigator, 'gpu', {
      configurable: true,
      value: { requestAdapter: async () => ({ name: 'fake' }) },
    });
    const found = await detectDeviceCapabilities();
    expect(found.webgpuAvailable).toBe(true);
  });

  it('classifies low, standard, high and unknown devices', () => {
    expect(classifyDevice(4, 8).deviceClass).toBe('LOW RESOURCE');
    expect(classifyDevice(8, 8).deviceClass).toBe('STANDARD');
    expect(classifyDevice(16, 8).deviceClass).toBe('HIGH RESOURCE');
    expect(classifyDevice(null, null).deviceClass).toBe('UNKNOWN');
    expect(classifyDevice(null, 4).budgetBytes).toBe(2_000_000_000);
  });

  it('keeps a conservative memory estimate and storage check', () => {
    expect(estimateRequiredMemory(1_000_000_000)).toBe(1_756_000_000);
    const tooLarge = assessModelFit(4_000_000_000, capabilities());
    expect(tooLarge.verdict).toBe('insufficient');
    expect(tooLarge.installable).toBe(false);
    const noStorage = assessModelFit(500_000_000, capabilities({
      storage: { usageBytes: 9_900_000_000, quotaBytes: 10_000_000_000, availableBytes: 100_000_000 },
    }));
    expect(noStorage.verdict).toBe('insufficient');
  });

  it('offers WASM fallback and warns when the estimate is tight', () => {
    const fit = assessModelFit(2_000_000_000, capabilities({ memoryBudgetBytes: 4_000_000_000 }));
    expect(fit.verdict).toBe('tight');
    expect(fit.reasons.join(' ')).toContain('WASM');
  });

  it('rejects a browser without a worker', () => {
    const fit = assessModelFit(100_000_000, capabilities({ workerAvailable: false }));
    expect(fit.installable).toBe(false);
  });
});

describe('local install inventory', () => {
  beforeEach(() => {
    useMemoryStorage();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('requires a full immutable revision', () => {
    expect(validInstall(install())).toBe(true);
    expect(validInstall(install({ revision: 'main' }))).toBe(false);
    expect(validInstall(install({ repo: '../../etc/passwd' }))).toBe(false);
    expect(validInstall(install({ runtimeFormat: 'wasm' as 'onnx' }))).toBe(false);
  });

  it('round-trips records and resolves only installed local ids', () => {
    saveInstalls([install()]);
    expect(loadInstalls()).toHaveLength(1);
    const resolved = specForModelId('local:org/Tiny-ONNX');
    expect(resolved).toMatchObject({ repo: 'org/Tiny-ONNX', revision: SHA, quantization: 'q4' });
    expect(specForModelId('local:missing/model')).toBeNull();
    expect(specForModelId(LOCAL_MODEL_ID)?.id).toBe(LOCAL_MODEL_ID);
  });

  it('keeps one record per model and updates last use', () => {
    let installs = upsertInstall([], install());
    installs = touchInstall(installs, install().id, 'webgpu');
    saveInstalls(installs);
    expect(installs).toHaveLength(1);
    expect(installs[0].lastDevice).toBe('webgpu');
    expect(installs[0].lastUsedAt).toBeGreaterThan(1_700_000_000_000);
    expect(removeInstall(installs, install().id)).toEqual([]);
    expect(localStorage.getItem(LOCAL_INSTALLS_KEY)).toBeTruthy();
  });

  it('detects cached models with no install record', () => {
    const artifacts = [
      { key: 'a', url: 'a', repo: 'org/Tiny-ONNX', revision: SHA, bytes: 10 },
      { key: 'b', url: 'b', repo: 'onnx-community/Qwen2.5-0.5B-Instruct', revision: 'main', bytes: 10 },
      { key: 'c', url: 'c', repo: 'other/Unknown', revision: SHA, bytes: 10 },
    ];
    expect(unregisteredArtifacts(artifacts, [install()])).toEqual([artifacts[2]]);
  });

  it('removes one exact repository cache and preserves Qwen', async () => {
    const entries = [
      { url: `https://huggingface.co/org/Tiny-ONNX/resolve/${SHA}/onnx/model_q4.onnx` },
      { url: 'https://huggingface.co/onnx-community/Qwen2.5-0.5B-Instruct/resolve/main/onnx/model_q4.onnx' },
    ];
    const fakeCache = {
      keys: async () => entries,
      delete: vi.fn(async (request: { url: string }) => {
        const index = entries.findIndex((item) => item.url === request.url);
        if (index >= 0) entries.splice(index, 1);
        return index >= 0;
      }),
    };
    vi.stubGlobal('caches', { open: async () => fakeCache });
    expect(await removeModelCache('org/Tiny-ONNX')).toBe(1);
    expect(entries).toHaveLength(1);
    expect(entries[0].url).toContain('Qwen2.5');
  });
});

describe('local installation planning', () => {
  beforeEach(() => useMemoryStorage());

  it('plans a pinned install with the chosen artifact', () => {
    const plan = planInstall(model(), capabilities());
    expect(plan.spec).toMatchObject({ repo: 'org/Tiny-ONNX', revision: SHA, quantization: 'q4' });
    expect(plan.downloadBytes).toBe(310_000_000);
    expect(buildLocalSpec(model())?.revision).toBe(SHA);
  });

  it('refuses unverified, mutable or duplicate installs', () => {
    expect(() => planInstall(model({ installable: false }), capabilities())).toThrow(/not verified/);
    expect(() => planInstall(model({ revision: 'main' }), capabilities())).toThrow(/SHA/);
    expect(() =>
      planInstall(model(), capabilities(), undefined, [install()]),
    ).toThrow(/already installed/);
  });

  it('refuses a WebGPU-only artifact on a WASM device', () => {
    const webgpuOnly = { ...quantization(), name: 'q4f16', runtime_dtype: 'q4f16' };
    expect(() =>
      planInstall(
        model({ quantizations: [webgpuOnly], download_bytes: webgpuOnly.download_bytes }),
        capabilities({ webgpuAvailable: false }),
        webgpuOnly,
      ),
    ).toThrow(/WebGPU/);
  });

  it('refuses a model that clearly exceeds the device budget', () => {
    const huge = quantization();
    huge.download_bytes = 8_000_000_000;
    huge.size_bytes = 8_000_000_000;
    expect(() =>
      planInstall(model({ quantizations: [huge], download_bytes: huge.download_bytes }), capabilities()),
    ).toThrow(/memory|budget|free/i);
  });

  it('records only pinned metadata and required files', () => {
    const plan = planInstall(model(), capabilities());
    const record = buildInstallRecord(plan, model(), 'webgpu', 123);
    expect(record).toMatchObject({
      id: 'local:org/Tiny-ONNX',
      revision: SHA,
      runtimeFormat: 'onnx',
      installedAt: 123,
      requiredFiles: ['config.json', 'tokenizer.json', 'tokenizer_config.json'],
    });
    expect(JSON.stringify(record)).not.toContain('tokenizer.model');
  });
});

class InstallWorker {
  static last: InstallWorker | null = null;
  static mode: 'success' | 'silent' = 'success';
  terminated = false;
  posted: { requestId?: string }[] = [];
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() {
    InstallWorker.last = this;
  }
  postMessage(message: { requestId?: string }) {
    this.posted.push(message);
    if (InstallWorker.mode === 'silent') return;
    setTimeout(() => {
      this.onmessage?.({ data: { type: 'progress', requestId: message.requestId, progress: 0.4, file: 'model.onnx' } });
      this.onmessage?.({ data: { type: 'installed', requestId: message.requestId, device: 'wasm' } });
    }, 0);
  }
  terminate() {
    this.terminated = true;
  }
}

function detail(modelValue = model()) {
  return {
    model: modelValue,
    repository_url: modelValue.repository_url,
    revision: modelValue.revision,
    installable: modelValue.installable,
    verified_at: '2026-01-01T00:00:00Z',
    cached: false,
  };
}

describe('explicit model installation', () => {
  beforeEach(() => {
    useMemoryStorage();
    InstallWorker.last = null;
    InstallWorker.mode = 'success';
    vi.stubGlobal('Worker', InstallWorker);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('reports progress, verifies the revision twice and returns a record', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(detail()), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    const progress: number[] = [];
    const record = await installLocalModel(model(), quantization(), capabilities(), {
      onProgress: (event) => progress.push(event.progress),
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(record.revision).toBe(SHA);
    expect(record.lastDevice).toBe('wasm');
    expect(progress).toContain(0.4);
    expect(InstallWorker.last?.terminated).toBe(true);
  });

  it('cancels without registering a model', async () => {
    InstallWorker.mode = 'silent';
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(detail()), { status: 200 })));
    const controller = new AbortController();
    const promise = installLocalModel(model(), quantization(), capabilities(), {
      signal: controller.signal,
    });
    await new Promise((resolve) => setTimeout(resolve, 0));
    controller.abort();
    await expect(promise).rejects.toThrow(/cancelled/i);
    expect(InstallWorker.last?.terminated).toBe(true);
    expect(loadInstalls()).toEqual([]);
  });

  it('refuses a revision that changed before download', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(detail(model({ revision: 'b'.repeat(40) }))), { status: 200 })),
    );
    await expect(installLocalModel(model(), quantization(), capabilities())).rejects.toThrow(/revision changed/i);
    expect(InstallWorker.last).toBeNull();
  });

  it('formats sizes without inventing values', () => {
    expect(formatBytes(null)).toBe('Unknown');
    expect(formatBytes(999)).toBe('999 B');
    expect(formatBytes(1_500)).toBe('1.5 KB');
    expect(formatBytes(1_500_000)).toBe('1.5 MB');
  });
});
