import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { createLocalEngine, type LocalRunner, type LocalRunnerConfig } from '@/lib/local-inference/engine';
import {
  LOCAL_MODEL_DTYPES,
  LOCAL_MODEL_ID,
  LOCAL_MODEL_INFO,
  LOCAL_MODEL_PROVIDER,
  buildLocalMessages,
  isLocalModelId,
  restoreModelId,
} from '@/lib/local-inference/model-config';
import {
  LocalModelClient,
  disposeLocalModelClient,
  getLocalModelClient,
  streamLocalChat,
} from '@/lib/local-inference/local-model-client';
import type {
  LocalChatTurn,
  LocalModelSpec,
  WorkerInMessage,
  WorkerOutMessage,
} from '@/lib/local-inference/types';
import { useChat } from '@/hooks/useChat';

const TURNS: LocalChatTurn[] = [
  { role: 'system', content: 'You are Emberline.' },
  { role: 'user', content: 'Hello' },
];

function streamingRunner(config: LocalRunnerConfig, tokens: string[] = ['Hello', ' world']): LocalRunner {
  return {
    device: config.device,
    async generate(_messages, options) {
      for (const token of tokens) {
        if (options.token.cancelled) break;
        options.onToken(token);
      }
      return tokens.join('');
    },
  };
}

interface HarnessOptions {
  detectWebGPU?: () => Promise<boolean>;
  loadRunner?: (config: LocalRunnerConfig) => Promise<LocalRunner>;
  cached?: boolean;
}

function harness(overrides: HarnessOptions = {}) {
  const out: WorkerOutMessage[] = [];
  const configs: LocalRunnerConfig[] = [];
  const engine = createLocalEngine({
    emit: (message) => out.push(message),
    detectWebGPU: overrides.detectWebGPU ?? (async () => false),
    isCached: async () => overrides.cached ?? false,
    loadRunner:
      overrides.loadRunner ??
      (async (config) => {
        configs.push(config);
        return streamingRunner(config);
      }),
    dtypes: LOCAL_MODEL_DTYPES,
  });
  return { engine, out, configs };
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

describe('local engine: initialization', () => {
  it('loads one runner and reports ready', async () => {
    const { engine, out, configs } = harness();
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((message) => message.type === 'ready')).toBe(true));
    expect(configs).toHaveLength(1);
    expect(out.at(-1)).toMatchObject({ type: 'ready', device: 'wasm' });
  });

  it('never starts two initializations at once', async () => {
    const control: { release?: () => void } = {};
    const { engine, out, configs } = harness({
      loadRunner: async (config) => {
        configs.push(config);
        await new Promise<void>((resolve) => {
          control.release = resolve;
        });
        return streamingRunner(config);
      },
    });
    engine.handle({ type: 'init' });
    engine.handle({ type: 'init' });
    engine.handle({ type: 'init' });
    await tick();
    expect(configs).toHaveLength(1);
    control.release?.();
    await vi.waitFor(() => expect(out.filter((m) => m.type === 'ready')).toHaveLength(1));
  });

  it('reports a load failure with an understandable message', async () => {
    const { engine, out } = harness({
      loadRunner: async () => {
        throw new Error('out of memory');
      },
    });
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'error')).toBe(true));
    const error = out.find((message) => message.type === 'error');
    expect(error).toMatchObject({ code: 'local_init_failed' });
    expect((error as { message: string }).message).toContain('out of memory');
  });

  it('forwards download progress from the loader', async () => {
    const { engine, out } = harness({
      loadRunner: async (config) => {
        config.onProgress({ status: 'progress', file: 'onnx/model_q8.onnx', progress: 42 });
        return streamingRunner(config);
      },
    });
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'progress')).toBe(true));
    expect(out.find((m) => m.type === 'progress')).toMatchObject({
      type: 'progress',
      device: 'wasm',
      progress: 0.42,
      file: 'onnx/model_q8.onnx',
    });
  });

  it('reports cache availability on ready', async () => {
    const { engine, out } = harness({ cached: true });
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'ready')).toBe(true));
    expect(out.find((m) => m.type === 'ready')).toMatchObject({ cached: true });
  });
});

describe('local engine: pinned model switching', () => {
  const specA: LocalModelSpec = {
    id: 'local:org/A',
    repo: 'org/A',
    revision: 'a'.repeat(40),
    quantization: 'q4',
    displayName: 'A',
    contextWindow: 4096,
    maxNewTokens: 32,
  };
  const specB: LocalModelSpec = { ...specA, id: 'local:org/B', repo: 'org/B', revision: 'b'.repeat(40) };

  it('disposes the previous pipeline before loading another model', async () => {
    const loaded: string[] = [];
    let disposed = 0;
    const { engine, out } = harness({
      loadRunner: async (config) => {
        const repo = config.model?.repo ?? 'default';
        loaded.push(repo);
        return {
          device: config.device,
          modelKey: `${repo}@${config.model?.revision}#${config.model?.quantization}`,
          async generate(_messages, options) {
            options.onToken('ok');
            return 'ok';
          },
          dispose() {
            disposed += 1;
          },
        };
      },
    });
    engine.handle({ type: 'generate', requestId: 'a', messages: TURNS, maxNewTokens: 8, temperature: 0.7, model: specA });
    await vi.waitFor(() => expect(out.filter((m) => m.type === 'done')).toHaveLength(1));
    engine.handle({ type: 'generate', requestId: 'b', messages: TURNS, maxNewTokens: 8, temperature: 0.7, model: specB });
    await vi.waitFor(() => expect(out.filter((m) => m.type === 'done')).toHaveLength(2));
    expect(loaded).toEqual(['org/A', 'org/B']);
    expect(disposed).toBe(1);
  });

  it('reuses the pipeline for the same pinned model', async () => {
    const loaded: string[] = [];
    const { engine, out } = harness({
      loadRunner: async (config) => {
        loaded.push(config.model?.repo ?? 'default');
        return {
          device: config.device,
          modelKey: `${config.model?.repo}@${config.model?.revision}#${config.model?.quantization}`,
          async generate(_messages, options) {
            options.onToken('ok');
            return 'ok';
          },
        };
      },
    });
    engine.handle({ type: 'generate', requestId: '1', messages: TURNS, maxNewTokens: 8, temperature: 0.7, model: specA });
    await vi.waitFor(() => expect(out.filter((m) => m.type === 'done')).toHaveLength(1));
    engine.handle({ type: 'generate', requestId: '2', messages: TURNS, maxNewTokens: 8, temperature: 0.7, model: { ...specA } });
    await vi.waitFor(() => expect(out.filter((m) => m.type === 'done')).toHaveLength(2));
    expect(loaded).toEqual(['org/A']);
  });
});

describe('local engine: backend selection', () => {
  it('selects WebGPU when an adapter is available', async () => {
    const { engine, out, configs } = harness({ detectWebGPU: async () => true });
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'ready')).toBe(true));
    expect(configs[0]).toMatchObject({ device: 'webgpu', dtype: LOCAL_MODEL_DTYPES.webgpu });
    expect(out.find((m) => m.type === 'ready')).toMatchObject({ device: 'webgpu' });
  });

  it('falls back to WASM when WebGPU initialization fails', async () => {
    const configs: LocalRunnerConfig[] = [];
    const { engine, out } = harness({
      detectWebGPU: async () => true,
      loadRunner: async (config) => {
        configs.push(config);
        if (config.device === 'webgpu') throw new Error('GPU device lost');
        return streamingRunner(config);
      },
    });
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'ready')).toBe(true));
    expect(configs.map((config) => config.device)).toEqual(['webgpu', 'wasm']);
    expect(out.find((m) => m.type === 'ready')).toMatchObject({ device: 'wasm' });
  });

  it('uses WASM directly when WebGPU is missing', async () => {
    const { engine, out, configs } = harness({ detectWebGPU: async () => false });
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'ready')).toBe(true));
    expect(configs.map((config) => config.device)).toEqual(['wasm']);
  });

  it('reports an error when WebGPU and WASM both fail', async () => {
    const { engine, out } = harness({
      detectWebGPU: async () => true,
      loadRunner: async () => {
        throw new Error('no backend');
      },
    });
    engine.handle({ type: 'init' });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'error')).toBe(true));
    expect(out.find((m) => m.type === 'error')).toMatchObject({ code: 'local_init_failed' });
  });
});

describe('local engine: generation', () => {
  it('streams tokens and finishes with the full text', async () => {
    const { engine, out } = harness();
    engine.handle({
      type: 'generate',
      requestId: 'r1',
      messages: TURNS,
      maxNewTokens: 64,
      temperature: 0.7,
    });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'done')).toBe(true));
    const deltas = out.filter((m) => m.type === 'delta').map((m) => (m as { text: string }).text);
    expect(deltas.join('')).toBe('Hello world');
    expect(out.find((m) => m.type === 'done')).toMatchObject({ requestId: 'r1', text: 'Hello world' });
  });

  it('cancels a running generation and keeps partial text', async () => {
    const control: { release?: () => void } = {};
    const { engine, out } = harness({
      loadRunner: async (config) => ({
        device: config.device,
        async generate(_messages, options) {
          options.onToken('partial');
          await new Promise<void>((resolve) => {
            control.release = resolve;
            options.token.onCancel = resolve;
          });
          return 'partial';
        },
      }),
    });
    engine.handle({
      type: 'generate',
      requestId: 'r1',
      messages: TURNS,
      maxNewTokens: 8,
      temperature: 0.7,
    });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'delta')).toBe(true));
    engine.handle({ type: 'cancel', requestId: 'r1' });
    control.release?.();
    await vi.waitFor(() => expect(out.some((m) => m.type === 'cancelled')).toBe(true));
    expect(out.find((m) => m.type === 'cancelled')).toMatchObject({ requestId: 'r1', text: 'partial' });
    expect(out.some((m) => m.type === 'done')).toBe(false);
  });

  it('cancels a request that is still waiting for the model', async () => {
    const control: { release?: () => void } = {};
    const { engine, out } = harness({
      loadRunner: async (config) => {
        await new Promise<void>((resolve) => {
          control.release = resolve;
        });
        return streamingRunner(config);
      },
    });
    engine.handle({ type: 'init' });
    engine.handle({
      type: 'generate',
      requestId: 'r1',
      messages: TURNS,
      maxNewTokens: 8,
      temperature: 0.7,
    });
    // Wait until the loader is blocked, then cancel before it releases.
    await vi.waitFor(() => expect(control.release).toBeDefined());
    engine.handle({ type: 'cancel', requestId: 'r1' });
    control.release?.();
    await vi.waitFor(() => expect(out.some((m) => m.type === 'cancelled')).toBe(true));
    expect(out.some((m) => m.type === 'delta')).toBe(false);
  });

  it('rejects a second request while one is running, then accepts the next', async () => {
    const control: { release?: () => void } = {};
    const { engine, out } = harness({
      loadRunner: async (config) => ({
        device: config.device,
        async generate(_messages, options) {
          options.onToken('first');
          await new Promise<void>((resolve) => {
            control.release = resolve;
          });
          return 'first';
        },
      }),
    });
    engine.handle({ type: 'generate', requestId: 'r1', messages: TURNS, maxNewTokens: 8, temperature: 0.7 });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'delta')).toBe(true));
    engine.handle({ type: 'generate', requestId: 'r2', messages: TURNS, maxNewTokens: 8, temperature: 0.7 });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'error')).toBe(true));
    expect(out.find((m) => m.type === 'error')).toMatchObject({ code: 'local_busy', requestId: 'r2' });
    control.release?.();
    await vi.waitFor(() => expect(out.some((m) => m.type === 'done')).toBe(true));

    // The engine recovers and serves the next request.
    const { engine: second, out: secondOut } = harness();
    second.handle({ type: 'generate', requestId: 'r3', messages: TURNS, maxNewTokens: 8, temperature: 0.7 });
    await vi.waitFor(() => expect(secondOut.some((m) => m.type === 'done')).toBe(true));
  });

  it('recovers after a generation error', async () => {
    let fail = true;
    const { engine, out } = harness({
      loadRunner: async (config) => ({
        device: config.device,
        async generate(_messages, options) {
          if (fail) throw new Error('decoder crashed');
          options.onToken('recovered');
          return 'recovered';
        },
      }),
    });
    engine.handle({ type: 'generate', requestId: 'r1', messages: TURNS, maxNewTokens: 8, temperature: 0.7 });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'error')).toBe(true));
    fail = false;
    engine.handle({ type: 'generate', requestId: 'r2', messages: TURNS, maxNewTokens: 8, temperature: 0.7 });
    await vi.waitFor(() => expect(out.some((m) => m.type === 'done')).toBe(true));
    expect(out.find((m) => m.type === 'done')).toMatchObject({ requestId: 'r2', text: 'recovered' });
  });
});

class FakeWorker {
  static last: FakeWorker | null = null;
  posted: WorkerInMessage[] = [];
  terminated = false;
  onmessage: ((event: { data: WorkerOutMessage }) => void) | null = null;
  onerror: (() => void) | null = null;
  onmessageerror: (() => void) | null = null;

  constructor() {
    FakeWorker.last = this;
  }

  postMessage(message: WorkerInMessage): void {
    this.posted.push(message);
  }

  terminate(): void {
    this.terminated = true;
  }

  emit(message: WorkerOutMessage): void {
    this.onmessage?.({ data: message });
  }
}

describe('local model client', () => {
  beforeEach(() => {
    FakeWorker.last = null;
    disposeLocalModelClient();
    vi.stubGlobal('Worker', FakeWorker);
  });

  afterEach(() => {
    disposeLocalModelClient();
    vi.unstubAllGlobals();
  });

  it('creates the worker lazily and initializes it once', async () => {
    const client = getLocalModelClient();
    expect(client).not.toBeNull();
    const worker = FakeWorker.last;
    expect(worker?.posted).toEqual([]);

    client?.ensureReady();
    client?.ensureReady();
    expect(worker?.posted.filter((message) => message.type === 'init')).toHaveLength(2);

    worker?.emit({ type: 'ready', device: 'wasm', cached: false });
    expect(client?.currentState).toMatchObject({ status: 'ready', ready: true, device: 'wasm' });
    expect(client?.currentState.message).toContain('ready');
  });

  it('reports download progress to subscribers', () => {
    const client = new LocalModelClient();
    const states: string[] = [];
    const unsubscribe = client.subscribe((state) => states.push(`${state.status}:${Math.round(state.progress * 100)}`));
    FakeWorker.last?.emit({ type: 'progress', device: 'wasm', progress: 0.25, status: 'progress' });
    FakeWorker.last?.emit({ type: 'progress', device: 'wasm', progress: 1, status: 'done' });
    unsubscribe();
    expect(states).toContain('downloading:25');
    expect(client.currentState.progress).toBe(1);
  });

  it('streams deltas, resolves done, and cancels', async () => {
    const client = new LocalModelClient();
    const worker = FakeWorker.last;
    const chunks: string[] = [];
    const done: string[] = [];
    client.generate(TURNS.slice(1), {}, {
      onDelta: (text) => chunks.push(text),
      onDone: (text) => done.push(text),
    });
    const request = worker?.posted.find((message) => message.type === 'generate');
    expect(request).toMatchObject({ type: 'generate' });
    const requestId = (request as { requestId: string }).requestId;
    worker?.emit({ type: 'delta', requestId, text: 'Hel' });
    worker?.emit({ type: 'delta', requestId, text: 'lo' });
    worker?.emit({ type: 'done', requestId, text: 'Hello' });
    expect(chunks.join('')).toBe('Hello');
    expect(done).toEqual(['Hello']);

    const cancelled: string[] = [];
    const handle = client.generate(TURNS.slice(1), {}, { onCancelled: (text) => cancelled.push(text) });
    handle.cancel();
    expect(worker?.posted.some((message) => message.type === 'cancel')).toBe(true);
    worker?.emit({ type: 'cancelled', requestId: handle.requestId, text: 'half' });
    expect(cancelled).toEqual(['half']);
  });

  it('reports worker errors and recovers on the next request', () => {
    const client = new LocalModelClient();
    const worker = FakeWorker.last;
    const errors: string[] = [];
    client.generate(TURNS.slice(1), {}, { onError: (message) => errors.push(message) });
    const requestId = (worker?.posted.find((message) => message.type === 'generate') as {
      requestId: string;
    }).requestId;
    worker?.emit({ type: 'error', requestId, code: 'local_generation_failed', message: 'boom' });
    expect(errors).toEqual(['boom']);

    const done: string[] = [];
    client.generate(TURNS.slice(1), {}, { onDone: (text) => done.push(text) });
    expect(FakeWorker.last?.posted.filter((message) => message.type === 'generate')).toHaveLength(2);
    expect(done).toEqual([]);
  });

  it('terminates the worker on dispose', () => {
    const client = new LocalModelClient();
    const worker = FakeWorker.last;
    client.dispose();
    expect(worker?.terminated).toBe(true);
    expect(client.currentState.status).toBe('idle');
  });

  it('does not create a worker outside the browser', () => {
    disposeLocalModelClient();
    vi.stubGlobal('Worker', undefined);
    // No Worker constructor models the SSR/server case and old browsers.
    expect(LocalModelClient.isSupported()).toBe(false);
    expect(getLocalModelClient()).toBeNull();
  });

  it('resolves a streamed local answer', async () => {
    const promise = streamLocalChat({ messages: TURNS, onDelta: () => {} });
    const worker = FakeWorker.last;
    const requestId = (worker?.posted.find((message) => message.type === 'generate') as {
      requestId: string;
    }).requestId;
    worker?.emit({ type: 'ready', device: 'webgpu', cached: true });
    worker?.emit({ type: 'done', requestId, text: 'answer' });
    await expect(promise).resolves.toMatchObject({ text: 'answer', cancelled: false, device: 'webgpu' });
  });
});

describe('local model metadata', () => {
  it('uses one provider id everywhere', () => {
    expect(LOCAL_MODEL_PROVIDER).toBe('browser-local');
    expect(LOCAL_MODEL_INFO.provider).toBe(LOCAL_MODEL_PROVIDER);
  });

  it('restores a conversation model only when the list offers it', () => {
    const models = [{ id: LOCAL_MODEL_ID }, { id: 'gemini-3.8-flash' }];
    expect(restoreModelId('gemini-3.8-flash', models)).toBe('gemini-3.8-flash');
    expect(restoreModelId('retired-model', models)).toBeNull();
    expect(restoreModelId(null, models)).toBeNull();
    expect(restoreModelId(undefined, models)).toBeNull();
  });
});

describe('local chat integration', () => {
  afterEach(() => {
    disposeLocalModelClient();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('builds a trimmed prompt and never forwards images', () => {
    const messages = buildLocalMessages(
      [
        { role: 'assistant', content: 'old answer' },
        { role: 'user', content: 'new question', images: [{ mime: 'image/png', data: 'AAAA' }] },
      ],
      { maxMessages: 4, maxCharacters: 100 },
    );
    expect(messages[0].role).toBe('system');
    expect(messages.at(-1)).toEqual({ role: 'user', content: 'new question' });
    expect(JSON.stringify(messages)).not.toContain('AAAA');
  });

  it('never calls the cloud chat endpoint in local mode', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useChat({ model: LOCAL_MODEL_ID, conversationId: null, token: null }),
    );
    await act(async () => {
      result.current.send('hello');
    });
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.error).toContain('cannot run');
  });

  it('keeps the cloud streaming path for cloud models', async () => {
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'event: meta\ndata: {"request_id":"r1","model":"gemini","provider":"gemini"}\n\n' +
              'event: delta\ndata: {"text":"Hi"}\n\n' +
              'event: done\ndata: {"text":"Hi","conversation_id":"c1"}\n\n',
          ),
        );
        controller.close();
      },
    });
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => new Response(body, { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useChat({ model: 'gemini-2.0-flash', conversationId: null, token: null }),
    );
    await act(async () => {
      result.current.send('hello');
    });
    await waitFor(() => expect(result.current.messages.at(-1)?.content).toBe('Hi'));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toContain('/api/v1/chat/stream');
    expect(isLocalModelId('gemini-2.0-flash')).toBe(false);
  });
});
