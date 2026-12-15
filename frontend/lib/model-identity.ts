/**
 * Emberline curated model identities (Phase 10.0).
 *
 * This is the client mirror of `backend/app/services/model_identity.py`.
 * Identities are display aliases only. Provider requests always use the real
 * provider model id returned in `ModelInfo.provider_model_id`/`remote_id`.
 *
 * Discovery models (Hugging Face Hub) and managed local installs (`local:*`)
 * are never renamed to dk_* identities.
 */

export const CURATED_MODEL_IDS = ['dk_alpha', 'dk_beta', 'dk_gamma', 'dk_delta'] as const;
export type CuratedModelId = (typeof CURATED_MODEL_IDS)[number];

export interface ModelIdentityCapabilities {
  text_input: boolean;
  text_output: boolean;
  image_input: boolean;
  image_output: boolean;
  audio_input: boolean;
  audio_transcription: boolean;
  audio_generation: boolean;
  image_generation: boolean;
  document_context: boolean;
  streaming: boolean;
  structured_output: boolean;
  local: boolean;
}

export interface ModelIdentityDefinition {
  id: CuratedModelId;
  slot: 'gemini' | 'groq_text' | 'groq_vision' | 'local_qwen';
  provider: 'gemini' | 'groq' | 'browser-local';
  runtime: 'hosted' | 'browser-local';
  description: string;
  /** Actual configured/default provider model id (diagnostics only). */
  defaultUnderlyingModel: string;
  /** True only for a provider-declared preview model. */
  preview?: boolean;
  legacyIds: readonly string[];
  capabilities: ModelIdentityCapabilities;
}

const HOSTED_TEXT: ModelIdentityCapabilities = {
  text_input: true,
  text_output: true,
  image_input: false,
  image_output: false,
  audio_input: false,
  audio_transcription: false,
  audio_generation: false,
  image_generation: false,
  document_context: true,
  streaming: true,
  structured_output: false,
  local: false,
};

const HOSTED_VISION: ModelIdentityCapabilities = {
  ...HOSTED_TEXT,
  image_input: true,
};

const LOCAL_TEXT: ModelIdentityCapabilities = {
  ...HOSTED_TEXT,
  document_context: false,
  local: true,
};

export const MODEL_IDENTITIES: readonly ModelIdentityDefinition[] = [
  {
    id: 'dk_alpha',
    slot: 'gemini',
    provider: 'gemini',
    runtime: 'hosted',
    description: 'Curated multimodal model for text and image understanding.',
    defaultUnderlyingModel: 'gemini-3.8-flash',
    preview: false,
    legacyIds: ['gemini-3.8-flash'],
    capabilities: HOSTED_VISION,
  },
  {
    id: 'dk_beta',
    slot: 'groq_text',
    provider: 'groq',
    runtime: 'hosted',
    description: 'Curated fast text model for general conversation and code.',
    defaultUnderlyingModel: 'openai/gpt-oss-120b',
    preview: false,
    legacyIds: ['groq-text'],
    capabilities: HOSTED_TEXT,
  },
  {
    id: 'dk_gamma',
    slot: 'groq_vision',
    provider: 'groq',
    runtime: 'hosted',
    description: 'Curated vision and document model for image understanding.',
    defaultUnderlyingModel: 'qwen/qwen3.8-27b',
    preview: true,
    legacyIds: ['groq-vision'],
    capabilities: HOSTED_VISION,
  },
  {
    id: 'dk_delta',
    slot: 'local_qwen',
    provider: 'browser-local',
    runtime: 'browser-local',
    description: 'Curated local text model that runs in this browser only.',
    defaultUnderlyingModel: 'onnx-community/Qwen2.5-0.5B-Instruct',
    preview: false,
    legacyIds: ['local:qwen2.5-0.5b-instruct'],
    capabilities: LOCAL_TEXT,
  },
] as const;

export const IDENTITY_BY_ID: Record<string, ModelIdentityDefinition> = Object.fromEntries(
  MODEL_IDENTITIES.map((identity) => [identity.id, identity]),
);

export function isCuratedModelId(id: string | null | undefined): id is CuratedModelId {
  return Boolean(id && (CURATED_MODEL_IDS as readonly string[]).includes(id));
}

/**
 * Resolve a stored/historical model id to its canonical curated identity.
 * Returns null for unknown ids, discovered HF ids and managed local installs.
 */
export function resolveCuratedIdentity(modelId: string | null | undefined): CuratedModelId | null {
  if (!modelId) return null;
  if (isCuratedModelId(modelId)) return modelId;
  const found = MODEL_IDENTITIES.find((identity) => identity.legacyIds.includes(modelId));
  return found ? found.id : null;
}

/** Resolve a legacy alias to a canonical id only if the current list offers it. */
export function resolveModelAlias(
  modelId: string,
  availableIds: readonly string[],
): string | null {
  if (availableIds.includes(modelId)) return modelId;
  const canonical = resolveCuratedIdentity(modelId);
  if (canonical && availableIds.includes(canonical)) return canonical;
  return null;
}

/** Friendly display name for history and diagnostics; unknown ids stay visible. */
export function displayModelName(modelId: string | null | undefined): string {
  if (!modelId) return '';
  const canonical = resolveCuratedIdentity(modelId);
  if (canonical) return canonical;
  return modelId;
}

export function curatedCapabilities(
  modelId: string | null | undefined,
): ModelIdentityCapabilities | null {
  const canonical = resolveCuratedIdentity(modelId);
  return canonical ? IDENTITY_BY_ID[canonical].capabilities : null;
}

/**
 * Client mirror of backend runtime capability validation. Returns a clear
 * user-facing reason when the selected model cannot run the request.
 */
export function incompatibilityReason(
  model: {
    id: string;
    vision?: boolean;
    document_context?: boolean;
    execution_mode?: string;
  } | null,
  requirements: {
    hasImages?: boolean;
    hasDocuments?: boolean;
    outputModality?: 'text' | 'image' | 'audio';
    hasAudio?: boolean;
  },
): string | null {
  if (!model) return 'Choose a model first.';
  const output = requirements.outputModality ?? 'text';
  const curated = curatedCapabilities(model.id);
  // Runtime model metadata wins over the default mirror because an operator
  // can configure a different provider model ID with narrower capabilities.
  const vision =
    typeof model.vision === 'boolean' ? model.vision : Boolean(curated?.image_input);
  const documentContext =
    typeof model.document_context === 'boolean'
      ? model.document_context
      : (curated?.document_context ?? model.id.startsWith('local:') === false);
  if (requirements.hasImages && !vision) {
    const alternatives = MODEL_IDENTITIES.filter((item) => item.capabilities.image_input)
      .map((item) => item.id)
      .join(' or ');
    return `${displayModelName(model.id)} cannot read images. Choose ${alternatives} to use an image.`;
  }
  if (requirements.hasDocuments && !documentContext) {
    return `${displayModelName(model.id)} cannot receive document context. Choose a hosted model such as dk_alpha or dk_beta.`;
  }
  if (requirements.hasAudio) {
    return 'Chat models do not accept raw audio. Use the Audio workspace to transcribe first.';
  }
  if (output === 'image') {
    return 'Chat models do not generate images. Open Image Studio to generate an image.';
  }
  if (output === 'audio') {
    return 'Chat models do not generate speech. Use the Audio workspace or the Speak action.';
  }
  return null;
}
