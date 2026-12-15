import type { ChatMessage, ModelInfo } from '../types';
import { resolveModelAlias } from '../model-identity';
import type { LocalChatTurn, LocalDevice, LocalModelSpec, LocalState } from './types';

/**
 * Optional browser-local model. Managed/local installs keep the `local:`
 * namespace; the built-in Qwen model is publicly shown as `dk_delta`.
 */
export const LOCAL_MODEL_ID = 'local:qwen2.5-0.5b-instruct';
export const DK_DELTA_ID = 'dk_delta';
export const LOCAL_MODEL_LABEL = 'Local · Qwen2.5 0.5B Instruct';
export const LOCAL_MODEL_DISPLAY_NAME = 'Qwen2.5-0.5B-Instruct';
export const LOCAL_MODEL_PROVIDER = 'browser-local';

/** Hugging Face repository consumed directly by Transformers.js. */
export const LOCAL_MODEL_REPO = 'onnx-community/Qwen2.5-0.5B-Instruct';

/** Cache name used by Transformers.js in the browser Cache API. */
export const LOCAL_MODEL_CACHE_NAME = 'transformers-cache';

/**
 * Quantization per backend. WebGPU uses 4-bit weights with fp32 compute; fp16
 * compute (`q4f16`) gives worse answers on some GPUs. WASM uses 8-bit.
 */
export const LOCAL_MODEL_DTYPES: Record<LocalDevice, string> = {
  webgpu: 'q4',
  wasm: 'q8',
};

/**
 * Conservative limits so a 0.5B model stays usable on modest hardware.
 * Context is trimmed on the UI thread before it reaches the model.
 */
export const LOCAL_MODEL_LIMITS = {
  maxNewTokens: 256,
  maxContextMessages: 12,
  maxContextCharacters: 6000,
  temperature: 0.7,
  contextWindow: 4096,
} as const;

export const LOCAL_MODEL_SPEC: LocalModelSpec = {
  id: LOCAL_MODEL_ID,
  repo: LOCAL_MODEL_REPO,
  // Legacy Qwen path keeps its existing behavior; managed installs always pin a SHA.
  revision: '',
  quantization: LOCAL_MODEL_DTYPES.wasm,
  displayName: LOCAL_MODEL_DISPLAY_NAME,
  contextWindow: LOCAL_MODEL_LIMITS.contextWindow,
  maxNewTokens: LOCAL_MODEL_LIMITS.maxNewTokens,
};

export const LOCAL_MODEL_SYSTEM_PROMPT =
  'You are Emberline, a concise and practical assistant. Answer in Markdown. ' +
  'Be direct, keep answers short unless the user asks for detail, and say when you are unsure.';

/** Model-card shaped entry for the existing model selector. */
export const LOCAL_MODEL_INFO: ModelInfo = {
  id: LOCAL_MODEL_ID,
  label: LOCAL_MODEL_LABEL,
  provider: LOCAL_MODEL_PROVIDER,
  vision: false,
  streaming: true,
  context_window: LOCAL_MODEL_LIMITS.contextWindow,
  max_output_tokens: LOCAL_MODEL_LIMITS.maxNewTokens,
  image_types: [],
  description:
    'Runs in this browser tab with ONNX Runtime Web. Text only. Downloads about 400 MB on first use.',
  free_tier: true,
};

export function isLocalModelId(id: string | null | undefined): boolean {
  return Boolean(id && (id.startsWith('local:') || id === DK_DELTA_ID));
}

/** Public selector entry for the built-in local model. */
export const DK_DELTA_MODEL_INFO: ModelInfo = {
  ...LOCAL_MODEL_INFO,
  id: DK_DELTA_ID,
  label: DK_DELTA_ID,
  description:
    'Curated local text model (Qwen2.5 0.5B Instruct) that runs in this browser tab. Downloads about 400 MB on first use.',
};

/**
 * Return a stored conversation model only when the current list offers it.
 * Historical aliases (gemini-3.8-flash, groq-text, groq-vision,
 * local:qwen2.5-0.5b-instruct) resolve to their canonical identity.
 */
export function restoreModelId(
  candidate: string | null | undefined,
  models: Pick<ModelInfo, 'id' | 'legacy_ids'>[],
): string | null {
  if (!candidate) return null;
  const direct = resolveModelAlias(
    candidate,
    models.map((item) => item.id),
  );
  if (direct) return direct;
  // Backend-provided legacy IDs include a configured custom GEMINI_MODEL.
  const legacy = models.find((item) => item.legacy_ids?.includes(candidate));
  return legacy ? legacy.id : null;
}

export function deviceLabel(device: LocalDevice | null): string {
  if (device === 'webgpu') return 'WebGPU';
  if (device === 'wasm') return 'WASM';
  return 'runtime';
}

/**
 * Detect a real WebGPU adapter. A `navigator.gpu` object alone is not enough:
 * some browsers expose it without a usable adapter.
 */
export async function detectWebGPU(): Promise<boolean> {
  if (typeof navigator === 'undefined' || !('gpu' in navigator)) return false;
  const gpu = (navigator as Navigator & { gpu?: { requestAdapter?: () => Promise<unknown> } }).gpu;
  if (!gpu?.requestAdapter) return false;
  try {
    const adapter = await gpu.requestAdapter();
    return Boolean(adapter);
  } catch {
    return false;
  }
}

/** Check whether the Transformers.js browser cache already holds files. */
export async function isModelCached(): Promise<boolean> {
  if (typeof caches === 'undefined') return false;
  try {
    return await caches.has(LOCAL_MODEL_CACHE_NAME);
  } catch {
    return false;
  }
}

/**
 * Turn the conversation into local chat turns.
 *
 * Only the newest messages inside a small budget are kept. Image data and
 * document contents are never forwarded to the local model.
 */
export function buildLocalMessages(
  history: Pick<ChatMessage, 'role' | 'content' | 'images'>[],
  limits: { maxMessages: number; maxCharacters: number } = {
    maxMessages: LOCAL_MODEL_LIMITS.maxContextMessages,
    maxCharacters: LOCAL_MODEL_LIMITS.maxContextCharacters,
  },
): LocalChatTurn[] {
  const recent = history.slice(-limits.maxMessages);
  let budget = limits.maxCharacters;
  const picked: LocalChatTurn[] = [];
  for (let index = recent.length - 1; index >= 0; index -= 1) {
    const message = recent[index];
    const content = (message.content ?? '').trim();
    if (!content) continue;
    if (content.length > budget) {
      if (picked.length === 0) {
        picked.unshift({ role: message.role, content: content.slice(-budget) });
      }
      break;
    }
    picked.unshift({ role: message.role, content });
    budget -= content.length;
  }
  return [{ role: 'system', content: LOCAL_MODEL_SYSTEM_PROMPT }, ...picked];
}

/** Short, plain-language status line for the composer. */
export function describeLocalState(state: LocalState): string {
  switch (state.status) {
    case 'idle':
      return 'Local model starts only when you send a message.';
    case 'detecting':
      return 'Checking browser support…';
    case 'downloading':
      return `Downloading model… ${Math.round(state.progress * 100)}%`;
    case 'loading':
      return state.message ?? 'Loading the local model…';
    case 'ready':
      return `Local model ready · ${deviceLabel(state.device)}`;
    case 'generating':
      return `Generating in your browser · ${deviceLabel(state.device)}`;
    case 'error':
      return state.message ?? 'The local model is not available.';
    default:
      return '';
  }
}

/** Reason shown when attachments are used with the text-only local model. */
export const LOCAL_MODEL_ATTACHMENT_NOTICE =
  'The local model is text-only. Images and documents are not sent to it. Select a cloud model to use attachments.';
