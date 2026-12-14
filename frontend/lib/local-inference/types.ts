/**
 * Shared types for the optional browser-local inference mode.
 *
 * Nothing in this folder runs during SSR or at import time: the worker is
 * created lazily, and `@huggingface/transformers` is imported only inside the
 * worker so the Next.js bundle and the server never touch it.
 */

export type LocalDevice = 'webgpu' | 'wasm';

export type LocalStatus =
  | 'idle'
  | 'detecting'
  | 'downloading'
  | 'loading'
  | 'ready'
  | 'generating'
  | 'error';

/** Raw progress report from the Transformers.js `progress_callback`. */
export interface DownloadProgress {
  status: 'initiate' | 'download' | 'progress' | 'done';
  file?: string;
  name?: string;
  progress?: number;
  loaded?: number;
  total?: number;
}

/** UI-facing snapshot of the local model. */
export interface LocalState {
  status: LocalStatus;
  device: LocalDevice | null;
  /** 0..1 download/load progress, or 1 when ready. */
  progress: number;
  message: string | null;
  ready: boolean;
}

export interface LocalChatTurn {
  role: 'system' | 'user' | 'assistant';
  content: string;
}

/** Messages from the UI thread to the worker. */
export type WorkerInMessage =
  | { type: 'init' }
  | {
      type: 'generate';
      requestId: string;
      messages: LocalChatTurn[];
      maxNewTokens: number;
      temperature: number;
    }
  | { type: 'cancel'; requestId: string }
  | { type: 'dispose' };

/** Messages from the worker to the UI thread. */
export type WorkerOutMessage =
  | { type: 'status'; status: LocalStatus; device?: LocalDevice | null; message?: string | null }
  | {
      type: 'progress';
      device: LocalDevice;
      file?: string;
      progress: number;
      status: DownloadProgress['status'];
    }
  | { type: 'ready'; device: LocalDevice; cached: boolean }
  | { type: 'delta'; requestId: string; text: string }
  | { type: 'done'; requestId: string; text: string }
  | { type: 'cancelled'; requestId: string; text: string }
  | { type: 'error'; requestId?: string; code: string; message: string };

export const LOCAL_IDLE_STATE: LocalState = {
  status: 'idle',
  device: null,
  progress: 0,
  message: null,
  ready: false,
};
