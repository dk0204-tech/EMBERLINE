import type {
  DownloadProgress,
  LocalChatTurn,
  LocalDevice,
  LocalModelSpec,
  WorkerInMessage,
  WorkerOutMessage,
} from './types';

/**
 * Cancellation token shared between the engine and the pipeline runner.
 * `onCancel` lets the runner interrupt an in-flight generation.
 */
export interface LocalCancelToken {
  cancelled: boolean;
  onCancel?: () => void;
}

export interface LocalRunner {
  device: LocalDevice;
  modelKey?: string;
  generate(
    messages: LocalChatTurn[],
    options: {
      maxNewTokens: number;
      temperature: number;
      token: LocalCancelToken;
      onToken: (text: string) => void;
    },
  ): Promise<string>;
  dispose?(): void | Promise<void>;
}

export interface LocalRunnerConfig {
  device: LocalDevice;
  dtype: string;
  model?: LocalModelSpec;
  onProgress: (progress: DownloadProgress) => void;
}

function modelKey(model?: LocalModelSpec): string | null {
  if (!model) return null;
  return `${model.repo}@${model.revision}#${model.quantization}`;
}

export interface LocalEngineDeps {
  emit: (message: WorkerOutMessage) => void;
  detectWebGPU: () => Promise<boolean>;
  isCached: () => Promise<boolean>;
  loadRunner: (config: LocalRunnerConfig) => Promise<LocalRunner>;
  dtypes: Record<LocalDevice, string>;
}

export interface LocalEngine {
  handle(message: WorkerInMessage): void;
}

function errorText(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return typeof error === 'string' ? error : 'Unknown error';
}

/**
 * Worker-side state machine.
 *
 * Keeps exactly one pipeline, runs exactly one initialization at a time, and
 * runs exactly one generation at a time. It is pure aside from the injected
 * dependencies, which makes it testable with fake runners.
 */
export function createLocalEngine(deps: LocalEngineDeps): LocalEngine {
  let runner: LocalRunner | null = null;
  let device: LocalDevice | null = null;
  let loadedKey: string | null = null;
  let initPromise: Promise<LocalRunner | null> | null = null;
  let active: { requestId: string; token: LocalCancelToken; text: string } | null = null;
  const cancelledIds = new Set<string>();

  async function initialize(model?: LocalModelSpec): Promise<LocalRunner | null> {
    const wantedKey = modelKey(model);
    if (runner && (wantedKey === null || wantedKey === loadedKey)) {
      deps.emit({ type: 'ready', device: runner.device, cached: true });
      return runner;
    }
    // Only one large pipeline may stay in memory. A different pinned model
    // disposes the previous pipeline before loading the next one.
    if (runner && wantedKey !== loadedKey) {
      await runner.dispose?.();
      runner = null;
      device = null;
      loadedKey = null;
    }
    // A second caller waits for the first initialization; it never starts one.
    if (initPromise) return initPromise;

    initPromise = (async (): Promise<LocalRunner | null> => {
      deps.emit({ type: 'status', status: 'detecting', message: 'Checking browser support…' });
      const cached = await deps.isCached().catch(() => false);
      const webgpu = await deps.detectWebGPU().catch(() => false);
      const devices: LocalDevice[] = webgpu ? ['webgpu', 'wasm'] : ['wasm'];
      let lastError: unknown = null;

      for (let index = 0; index < devices.length; index += 1) {
        const candidate = devices[index];
        if (index > 0) {
          deps.emit({
            type: 'status',
            status: 'loading',
            device: candidate,
            message: 'WebGPU could not start the model. Falling back to WASM…',
          });
        } else {
          deps.emit({
            type: 'status',
            status: 'downloading',
            device: candidate,
            message:
              candidate === 'webgpu'
                ? 'Preparing the local model on WebGPU…'
                : 'Preparing the local model on WASM…',
          });
        }

        try {
          const loaded = await deps.loadRunner({
            device: candidate,
            dtype: model?.quantization ?? deps.dtypes[candidate],
            model,
            onProgress: (progress) => {
              deps.emit({
                type: 'progress',
                device: candidate,
                file: progress.file ?? progress.name,
                progress: typeof progress.progress === 'number' ? progress.progress / 100 : 0,
                status: progress.status,
              });
            },
          });
          runner = loaded;
          device = candidate;
          loadedKey = modelKey(model);
          deps.emit({ type: 'ready', device: candidate, cached });
          return loaded;
        } catch (error) {
          lastError = error;
        }
      }

      deps.emit({
        type: 'error',
        code: 'local_init_failed',
        message:
          'The local model could not start in this browser. WebGPU and WASM both failed. ' +
          errorText(lastError),
      });
      return null;
    })();

    try {
      return await initPromise;
    } finally {
      initPromise = null;
    }
  }

  async function generate(message: Extract<WorkerInMessage, { type: 'generate' }>): Promise<void> {
    const { requestId } = message;

    if (active) {
      deps.emit({
        type: 'error',
        requestId,
        code: 'local_busy',
        message: 'The local model is already answering. Stop the current answer first.',
      });
      return;
    }

    if (cancelledIds.has(requestId)) {
      cancelledIds.delete(requestId);
      deps.emit({ type: 'cancelled', requestId, text: '' });
      return;
    }

    const loaded =
      runner && (message.model ? runner.modelKey === modelKey(message.model) : true)
        ? runner
        : await initialize(message.model);
    if (!loaded) {
      deps.emit({
        type: 'error',
        requestId,
        code: 'local_init_failed',
        message: 'The local model is not available in this browser.',
      });
      return;
    }

    // The user may have cancelled while the model was still loading.
    if (cancelledIds.has(requestId)) {
      cancelledIds.delete(requestId);
      deps.emit({ type: 'cancelled', requestId, text: '' });
      return;
    }

    const token: LocalCancelToken = { cancelled: false };
    const entry = { requestId, token, text: '' };
    active = entry;
    deps.emit({ type: 'status', status: 'generating', device: loaded.device });

    try {
      const full = await loaded.generate(message.messages, {
        maxNewTokens: message.maxNewTokens,
        temperature: message.temperature,
        token,
        onToken: (chunk) => {
          if (!chunk || active !== entry) return;
          entry.text += chunk;
          deps.emit({ type: 'delta', requestId, text: chunk });
        },
      });
      if (active !== entry) return;
      const text = (full || entry.text).trim();
      if (token.cancelled) deps.emit({ type: 'cancelled', requestId, text });
      else deps.emit({ type: 'done', requestId, text });
    } catch (error) {
      if (active !== entry) return;
      if (token.cancelled) {
        deps.emit({ type: 'cancelled', requestId, text: entry.text.trim() });
      } else {
        deps.emit({
          type: 'error',
          requestId,
          code: 'local_generation_failed',
          message: `The local model failed to generate an answer. ${errorText(error)}`,
        });
      }
    } finally {
      if (active === entry) {
        active = null;
        deps.emit({ type: 'status', status: 'ready', device: runner?.device ?? device });
      }
    }
  }

  function handle(message: WorkerInMessage): void {
    if (message.type === 'init') {
      void initialize(message.model);
      return;
    }
    if (message.type === 'generate') {
      void generate(message);
      return;
    }
    if (message.type === 'cancel') {
      cancelledIds.add(message.requestId);
      if (active?.requestId === message.requestId) {
        active.token.cancelled = true;
        active.token.onCancel?.();
      }
      return;
    }
    if (message.type === 'dispose') {
      void runner?.dispose?.();
      runner = null;
      device = null;
      loadedKey = null;
      active = null;
      cancelledIds.clear();
    }
  }

  return { handle };
}
