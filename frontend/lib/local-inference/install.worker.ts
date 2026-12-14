/** Explicit install worker. Loads one pinned ONNX model, then disposes it. */
import type { LocalDevice } from './types';

interface ProgressReport {
  status: 'initiate' | 'download' | 'progress' | 'done';
  file?: string;
  name?: string;
  progress?: number;
  loaded?: number;
  total?: number;
}

interface InstallMessage {
  type: 'install';
  requestId: string;
  repo: string;
  revision: string;
  quantization: string;
}

interface TransformersModule {
  pipeline: (task: string, model: string, options: Record<string, unknown>) => Promise<unknown>;
  env: Record<string, unknown> & { allowLocalModels?: boolean; useBrowserCache?: boolean };
}

const scope = self as unknown as {
  postMessage: (message: unknown) => void;
  addEventListener: (type: 'message', listener: (event: MessageEvent) => void) => void;
};

const REPO = /^[A-Za-z0-9][A-Za-z0-9._-]{0,95}\/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$/;
const SHA = /^[a-f0-9]{40}$/;

async function run(message: InstallMessage): Promise<void> {
  if (!REPO.test(message.repo) || !SHA.test(message.revision)) {
    throw new Error('The model revision is not safe to install.');
  }
  const library = (await import('@huggingface/transformers')) as unknown as TransformersModule;
  library.env.allowLocalModels = false;
  library.env.useBrowserCache = true;

  const devices: LocalDevice[] = [];
  const gpu = (navigator as Navigator & { gpu?: { requestAdapter?: () => Promise<unknown> } }).gpu;
  if (gpu?.requestAdapter) {
    try {
      if (await gpu.requestAdapter()) devices.push('webgpu');
    } catch {
      /* use WASM */
    }
  }
  devices.push('wasm');
  let lastError: unknown = null;

  for (const device of devices) {
    let pipeline: { dispose?: () => void | Promise<void> } | null = null;
    try {
      const loaded = await library.pipeline('text-generation', message.repo, {
        device,
        dtype: message.quantization,
        revision: message.revision,
        progress_callback: (report: ProgressReport) => {
          scope.postMessage({
            type: 'progress',
            requestId: message.requestId,
            status: report.status,
            file: report.file ?? report.name,
            progress: typeof report.progress === 'number' ? report.progress / 100 : 0,
            loaded: report.loaded,
            total: report.total,
          });
        },
      });
      pipeline = loaded as { dispose?: () => void | Promise<void> };
      await pipeline.dispose?.();
      scope.postMessage({
        type: 'installed',
        requestId: message.requestId,
        device,
        revision: message.revision,
      });
      return;
    } catch (error) {
      lastError = error;
      try {
        await pipeline?.dispose?.();
      } catch {
        /* ignore */
      }
    }
  }
  throw lastError instanceof Error ? lastError : new Error('The model could not be installed.');
}

scope.addEventListener('message', (event: MessageEvent) => {
  const message = event.data as InstallMessage;
  if (message?.type !== 'install') return;
  void run(message).catch((error: unknown) => {
    scope.postMessage({
      type: 'error',
      requestId: message.requestId,
      message: error instanceof Error && error.message ? error.message : 'The model could not be installed.',
    });
  });
});
