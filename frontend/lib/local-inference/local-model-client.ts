import { LOCAL_MODEL_LIMITS, LOCAL_MODEL_PROVIDER, LOCAL_MODEL_SPEC } from './model-config';
import {
  LOCAL_IDLE_STATE,
  type LocalChatTurn,
  type LocalDevice,
  type LocalModelSpec,
  type LocalState,
  type LocalStatus,
  type WorkerInMessage,
  type WorkerOutMessage,
} from './types';

export interface LocalGenerationHandlers {
  onDelta?: (text: string) => void;
  onDone?: (text: string) => void;
  onCancelled?: (text: string) => void;
  onError?: (message: string) => void;
}

export interface LocalGenerationHandle {
  requestId: string;
  cancel(): void;
}

export interface LocalRunResult {
  text: string;
  device: LocalDevice | null;
  cancelled: boolean;
  error: string | null;
}

type StateListener = (state: LocalState) => void;

const UNSUPPORTED_MESSAGE =
  'This browser cannot run a Web Worker, so the local model is not available.';

function newRequestId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return `local-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Thin typed wrapper around the local inference worker.
 *
 * The worker is created lazily and only in the browser. Exactly one instance
 * is shared per page so a model is loaded once, then reused.
 */
export class LocalModelClient {
  private worker: Worker | null = null;
  private state: LocalState = LOCAL_IDLE_STATE;
  private readonly listeners = new Set<StateListener>();
  private readonly pending = new Map<string, LocalGenerationHandlers>();

  static isSupported(): boolean {
    return typeof window !== 'undefined' && typeof Worker !== 'undefined';
  }

  constructor() {
    if (LocalModelClient.isSupported()) this.spawn();
  }

  get currentState(): LocalState {
    return this.state;
  }

  private spawn(): void {
    if (this.worker) return;
    const worker = new Worker(new URL('./local-model.worker.ts', import.meta.url), {
      type: 'module',
      name: 'emberline-local-model',
    });
    worker.onmessage = (event: MessageEvent) => {
      this.receive(event.data as WorkerOutMessage);
    };
    worker.onerror = () => {
      this.fail('The local model worker stopped unexpectedly.');
    };
    worker.onmessageerror = () => {
      this.fail('The local model worker sent a message that could not be read.');
    };
    this.worker = worker;
  }

  private fail(message: string): void {
    this.setState({ status: 'error', message, ready: false });
    for (const [requestId, handlers] of this.pending) {
      handlers.onError?.(message);
      this.pending.delete(requestId);
    }
  }

  private setState(patch: Partial<LocalState>): void {
    this.state = { ...this.state, ...patch };
    for (const listener of this.listeners) listener(this.state);
  }

  subscribe(listener: StateListener): () => void {
    this.listeners.add(listener);
    listener(this.state);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private receive(message: WorkerOutMessage): void {
    switch (message.type) {
      case 'status':
        this.setState({
          status: message.status as LocalStatus,
          device: message.device ?? this.state.device,
          message: message.message ?? null,
          ready: message.status === 'ready' || this.state.ready,
        });
        return;
      case 'progress':
        this.setState({
          status: 'downloading',
          device: message.device,
          progress: Math.min(1, Math.max(0, message.progress)),
          message:
            message.status === 'initiate'
              ? 'Preparing the model download…'
              : `Downloading the local model… ${Math.round(
                  Math.min(1, Math.max(0, message.progress)) * 100,
                )}%`,
        });
        return;
      case 'ready':
        this.setState({
          status: 'ready',
          device: message.device,
          progress: 1,
          ready: true,
          message: message.cached ? 'Local model ready from browser cache.' : 'Local model ready.',
        });
        return;
      case 'delta':
        this.pending.get(message.requestId)?.onDelta?.(message.text);
        return;
      case 'done': {
        const handlers = this.pending.get(message.requestId);
        this.pending.delete(message.requestId);
        this.setState({ status: 'ready', progress: 1, ready: true });
        handlers?.onDone?.(message.text);
        return;
      }
      case 'cancelled': {
        const handlers = this.pending.get(message.requestId);
        this.pending.delete(message.requestId);
        this.setState({ status: 'ready', progress: 1 });
        handlers?.onCancelled?.(message.text);
        return;
      }
      case 'error': {
        if (message.requestId) {
          const handlers = this.pending.get(message.requestId);
          this.pending.delete(message.requestId);
          handlers?.onError?.(message.message);
          return;
        }
        this.fail(message.message);
        return;
      }
      default:
        return;
    }
  }

  /** Ask the worker to load the model without generating anything. */
  ensureReady(): void {
    if (!this.worker) {
      this.fail(UNSUPPORTED_MESSAGE);
      return;
    }
    if (this.state.ready) return;
    this.setState({ status: 'detecting', message: 'Starting the local model…' });
    this.post({ type: 'init', model: LOCAL_MODEL_SPEC });
  }

  generate(
    messages: LocalChatTurn[],
    options: { maxNewTokens?: number; temperature?: number; model?: LocalModelSpec } = {},
    handlers: LocalGenerationHandlers = {},
  ): LocalGenerationHandle {
    if (!this.worker) {
      handlers.onError?.(UNSUPPORTED_MESSAGE);
      return { requestId: '', cancel() {} };
    }
    const requestId = newRequestId();
    this.pending.set(requestId, handlers);
    this.setState({ status: this.state.ready ? 'generating' : this.state.status });
    this.post({
      type: 'generate',
      requestId,
      messages,
      maxNewTokens: options.maxNewTokens ?? LOCAL_MODEL_LIMITS.maxNewTokens,
      temperature: options.temperature ?? LOCAL_MODEL_LIMITS.temperature,
      model: options.model ?? LOCAL_MODEL_SPEC,
    });
    return { requestId, cancel: () => this.cancel(requestId) };
  }

  cancel(requestId: string): void {
    if (!requestId || !this.worker) return;
    this.post({ type: 'cancel', requestId });
  }

  private post(message: WorkerInMessage): void {
    this.worker?.postMessage(message);
  }

  /** Stop generation, drop the pipeline and terminate the worker. */
  dispose(): void {
    if (!this.worker) {
      this.setState({ ...LOCAL_IDLE_STATE });
      return;
    }
    this.post({ type: 'dispose' });
    this.worker.terminate();
    this.worker = null;
    for (const [requestId, handlers] of this.pending) {
      handlers.onError?.('The local model was stopped.');
      this.pending.delete(requestId);
    }
    this.setState({ ...LOCAL_IDLE_STATE });
  }
}

let sharedClient: LocalModelClient | null = null;

/**
 * Get the shared local model client. Returns `null` when the code runs outside
 * a browser or the browser has no Worker support. Never called at import time.
 */
export function getLocalModelClient(): LocalModelClient | null {
  if (!LocalModelClient.isSupported()) return null;
  if (!sharedClient) sharedClient = new LocalModelClient();
  return sharedClient;
}

/** Terminate the worker and drop the shared instance. */
export function disposeLocalModelClient(): void {
  sharedClient?.dispose();
  sharedClient = null;
}

/**
 * Run one local generation and resolve when it finishes, fails or is
 * cancelled. Status snapshots are reported through `onState`.
 */
export async function streamLocalChat(options: {
  messages: LocalChatTurn[];
  maxNewTokens?: number;
  temperature?: number;
  model?: LocalModelSpec;
  signal?: AbortSignal;
  onState?: (state: LocalState) => void;
  onDelta: (text: string) => void;
}): Promise<LocalRunResult> {
  const client = getLocalModelClient();
  if (!client) {
    return { text: '', device: null, cancelled: false, error: UNSUPPORTED_MESSAGE };
  }

  const activeClient: LocalModelClient = client;
  const unsubscribe = options.onState ? activeClient.subscribe(options.onState) : () => {};
  if (options.signal?.aborted) {
    unsubscribe();
    return { text: '', device: activeClient.currentState.device, cancelled: true, error: null };
  }

  return new Promise<LocalRunResult>((resolve) => {
    let text = '';
    let settled = false;
    let handle: LocalGenerationHandle | null = null;

    const finish = (result: LocalRunResult) => {
      if (settled) return;
      settled = true;
      options.signal?.removeEventListener('abort', onAbort);
      unsubscribe();
      resolve(result);
    };

    const onAbort = () => {
      handle?.cancel();
      finish({ text, device: activeClient.currentState.device, cancelled: true, error: null });
    };

    options.signal?.addEventListener('abort', onAbort, { once: true });

    handle = activeClient.generate(
      options.messages,
      {
        maxNewTokens: options.maxNewTokens,
        temperature: options.temperature,
        model: options.model,
      },
      {
        onDelta: (chunk) => {
          if (settled) return;
          text += chunk;
          options.onDelta(chunk);
        },
        onDone: (full) =>
          finish({
            text: full || text,
            device: activeClient.currentState.device,
            cancelled: false,
            error: null,
          }),
        onCancelled: (partial) =>
          finish({
            text: partial || text,
            device: activeClient.currentState.device,
            cancelled: true,
            error: null,
          }),
        onError: (message) =>
          finish({ text, device: activeClient.currentState.device, cancelled: false, error: message }),
      },
    );
  });
}

export { LOCAL_MODEL_PROVIDER };
