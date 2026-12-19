import { isLocalModelId, LOCAL_MODEL_LIMITS } from './local-inference/model-config';
import type {
  ChatMessage,
  GenerationMetadata,
  ModelInfo,
  ResponseLength,
  ResponseMode,
} from './types';

export const MODE_LABELS: Record<ResponseMode, string> = {
  fast: 'Fast',
  balanced: 'Balanced',
  deep: 'Deep',
};

export const LENGTH_LABELS: Record<ResponseLength, string> = {
  concise: 'Concise',
  standard: 'Standard',
  detailed: 'Detailed',
};

export const LENGTH_OUTPUT_TOKENS: Record<ResponseLength, number> = {
  concise: 1_024,
  standard: 4_096,
  detailed: 8_192,
};

const MESSAGE_OVERHEAD_TOKENS = 8;
// Generic conservative estimate for providers without a verified per-image
// value (for example Gemini). Qwen 3.8 27B supplies 2,048 in model metadata.
const DEFAULT_IMAGE_TOKENS = 1_600;
const SYSTEM_RESERVE_TOKENS = 600;
const PROVIDER_OVERHEAD_TOKENS = 32;
const NOTICE_RESERVE_TOKENS = 96;

/**
 * Conservative local estimate mirroring the backend estimator. It never
 * uploads content or calls a token service. It is explicitly shown as an
 * estimate, never as a provider-reported token count.
 */
export function estimateTextTokens(text: string): number {
  if (!text) return 1;
  let tokens = 0;
  let index = 0;
  while (index < text.length) {
    const code = text.charCodeAt(index);
    if (code >= 128) {
      const bytes = new TextEncoder().encode(text[index]).length;
      tokens += Math.max(0.75, bytes / 2);
      index += 1;
    } else if (/[A-Za-z0-9]/.test(text[index])) {
      let end = index + 1;
      while (end < text.length && /[A-Za-z0-9]/.test(text[end])) end += 1;
      tokens += (end - index) / 3;
      index = end;
    } else if (/\s/.test(text[index])) {
      let end = index + 1;
      while (end < text.length && /\s/.test(text[end])) end += 1;
      tokens += Math.max(0.25, (end - index) * 0.2);
      index = end;
    } else {
      tokens += 0.75;
      index += 1;
    }
  }
  return Math.max(1, Math.ceil(tokens));
}

export interface GenerationControls {
  supportedModes: ResponseMode[];
  supportedLengths: ResponseLength[];
  lengthOutputs: Partial<Record<ResponseLength, number>>;
  defaultMode: ResponseMode;
  defaultLength: ResponseLength;
  reasoningSupported: boolean;
  local: boolean;
  limitations: string[];
}

function asMode(value: string): ResponseMode | null {
  return value === 'fast' || value === 'balanced' || value === 'deep' ? value : null;
}

function asLength(value: string): ResponseLength | null {
  return value === 'concise' || value === 'standard' || value === 'detailed'
    ? value
    : null;
}

function fromMetadata(meta: GenerationMetadata): GenerationControls {
  const supportedModes = meta.supported_modes
    .map(asMode)
    .filter((item): item is ResponseMode => item !== null);
  const supportedLengths = meta.supported_lengths
    .map(asLength)
    .filter((item): item is ResponseLength => item !== null);
  const lengthOutputs: Partial<Record<ResponseLength, number>> = {};
  for (const length of supportedLengths) {
    const output = Number(meta.length_output_tokens?.[length]);
    if (Number.isFinite(output) && output > 0) lengthOutputs[length] = output;
  }
  return {
    supportedModes: supportedModes.length ? supportedModes : ['balanced'],
    supportedLengths: supportedLengths.length ? supportedLengths : ['standard'],
    lengthOutputs,
    defaultMode: asMode(meta.default_mode) ?? 'balanced',
    defaultLength: asLength(meta.default_length) ?? 'standard',
    reasoningSupported: Boolean(meta.reasoning_supported),
    local: Boolean(meta.local),
    limitations: Array.isArray(meta.limitations) ? meta.limitations : [],
  };
}

/**
 * Controls supported by the selected model. Unsupported controls are not shown.
 * Browser-local models expose no reasoning modes; only their fixed limits.
 */
export function generationControlsFor(model: ModelInfo | null | undefined): GenerationControls {
  const local = Boolean(model && (isLocalModelId(model.id) || model.provider === 'browser-local'));
  if (local) {
    const specContext = model?.context_window || LOCAL_MODEL_LIMITS.contextWindow;
    const maxOutput = model?.max_output_tokens || LOCAL_MODEL_LIMITS.maxNewTokens;
    return {
      supportedModes: [],
      supportedLengths: ['concise'],
      lengthOutputs: { concise: maxOutput },
      defaultMode: 'fast',
      defaultLength: 'concise',
      reasoningSupported: false,
      local: true,
      limitations: [
        `Lightweight local model: about ${Math.round(specContext / 1024)}K context, ${maxOutput} output tokens, ${LOCAL_MODEL_LIMITS.maxContextCharacters.toLocaleString()} input characters and ${LOCAL_MODEL_LIMITS.maxContextMessages} previous messages.`,
        'Not recommended for complex reasoning, code review or large documents. Text only.',
        'It runs in this browser and never switches to a hosted provider automatically.',
      ],
    };
  }
  if (model?.generation) return fromMetadata(model.generation);
  const contextWindow = model?.context_window || 32_000;
  const maxOutput = model?.max_output_tokens || 4_096;
  const cap = Math.min(maxOutput, LENGTH_OUTPUT_TOKENS.detailed);
  const supportedLengths = (Object.keys(LENGTH_OUTPUT_TOKENS) as ResponseLength[]).filter(
    (length) => Math.min(LENGTH_OUTPUT_TOKENS[length], maxOutput, cap) >= 256,
  );
  const lengthOutputs: Partial<Record<ResponseLength, number>> = {};
  for (const length of supportedLengths) {
    lengthOutputs[length] = Math.min(LENGTH_OUTPUT_TOKENS[length], maxOutput, cap);
  }
  return {
    supportedModes: ['balanced'],
    supportedLengths: supportedLengths.length ? supportedLengths : ['standard'],
    lengthOutputs,
    defaultMode: 'balanced',
    defaultLength: supportedLengths.includes('standard') ? 'standard' : supportedLengths[0],
    reasoningSupported: false,
    local: false,
    limitations: [
      `No verified per-model reasoning controls are declared (context ${contextWindow.toLocaleString()} tokens).`,
    ],
  };
}

export interface ContextUsage {
  estimatedInputTokens: number;
  contextWindow: number;
  responseBudgetTokens: number;
  safetyMarginTokens: number;
  inputRoomTokens: number;
  localCharacterCount: number;
  localCharacterLimit: number;
  overLimit: boolean;
}

export function estimateContextUsage(input: {
  messages: Pick<ChatMessage, 'role' | 'content' | 'images'>[];
  draft: string;
  model: ModelInfo | null | undefined;
  responseLength?: ResponseLength;
}): ContextUsage {
  const controls = generationControlsFor(input.model);
  const local = controls.local;
  const contextWindow = local
    ? input.model?.context_window || LOCAL_MODEL_LIMITS.contextWindow
    : input.model?.context_window || 32_000;
  const responseLength =
    input.responseLength && controls.lengthOutputs[input.responseLength]
      ? input.responseLength
      : controls.defaultLength;
  const responseBudgetTokens =
    controls.lengthOutputs[responseLength] ||
    (local ? LOCAL_MODEL_LIMITS.maxNewTokens : Math.min(4_096, input.model?.max_output_tokens || 4_096));
  const safetyMarginTokens = Math.min(2_048, Math.max(256, Math.floor(contextWindow / 50)));
  const imageTokens = local
    ? 0
    : input.model?.generation?.image_tokens_per_image ?? DEFAULT_IMAGE_TOKENS;
  let messageTokens = 0;
  for (const message of input.messages) {
    if (!message.content.trim() && !message.images?.length) continue;
    messageTokens +=
      estimateTextTokens(message.content ?? '') +
      imageTokens * (message.images?.length ?? 0) +
      MESSAGE_OVERHEAD_TOKENS;
  }
  if (input.draft.trim()) messageTokens += estimateTextTokens(input.draft) + MESSAGE_OVERHEAD_TOKENS;
  const fixed =
    SYSTEM_RESERVE_TOKENS + PROVIDER_OVERHEAD_TOKENS + NOTICE_RESERVE_TOKENS;
  const estimatedInputTokens = fixed + messageTokens;
  const inputRoomTokens = Math.max(
    0,
    contextWindow - responseBudgetTokens - safetyMarginTokens - estimatedInputTokens,
  );
  const localCharacterCount = [...input.messages, { content: input.draft }].reduce(
    (total, message) => total + (message.content ?? '').trim().length,
    0,
  );
  const localCharacterLimit = LOCAL_MODEL_LIMITS.maxContextCharacters;
  const overLimit = local
    ? localCharacterCount > localCharacterLimit ||
      estimatedInputTokens + responseBudgetTokens + safetyMarginTokens > contextWindow
    : estimatedInputTokens + responseBudgetTokens + safetyMarginTokens > contextWindow;
  return {
    estimatedInputTokens,
    contextWindow,
    responseBudgetTokens,
    safetyMarginTokens,
    inputRoomTokens,
    localCharacterCount,
    localCharacterLimit,
    overLimit,
  };
}
