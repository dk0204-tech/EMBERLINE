/**
 * Client-side model orchestration (Phase 7).
 *
 * This layer consumes the existing executable catalogue (`api.models()`,
 * Model Hub and the backend LocalModelCatalogue) plus the browser's installed
 * local inventory. It introduces no second registry and no provider calls:
 * recommendations are computed purely from metadata already on the client.
 *
 * Default mode is recommendation only. Automatic selection is opt-in and,
 * even then, never switches from a local model to a hosted one without the
 * user's own action.
 */

import type { ModelInfo } from './types';
import { isLocalModelId } from './local-inference/model-config';
import { displayModelName } from './model-identity';
import type { DeviceCapabilities } from './local-inference/device';
import { assessModelFit } from './local-inference/device';
import type { LocalInstall } from './local-inference/inventory';

/* ------------------------------------------------------------------ */
/* Task taxonomy                                                       */
/* ------------------------------------------------------------------ */

export const TASK_IDS = [
  'general',
  'coding',
  'reasoning',
  'mathematics',
  'summarisation',
  'translation',
  'research',
  'vision',
  'document-qa',
  'document-summary',
  'data-analysis',
  'long-form-writing',
  'audio-transcription',
  'speech-generation',
  'fast-response',
  'local-only',
  'image-generation',
] as const;

export type TaskId = (typeof TASK_IDS)[number];

export interface TaskOption {
  id: TaskId;
  label: string;
  description: string;
  /** Minimum verified context this task prefers (soft in scoring, hard only when known). */
  requiredContext: number | null;
  needsVision: boolean;
  needsDocument?: boolean;
  needsLocal?: boolean;
  needsFast?: boolean;
  needsReasoning?: boolean;
  minOutputTokens?: number;
}

export const TASK_OPTIONS: readonly TaskOption[] = [
  {
    id: 'general',
    label: 'General',
    description: 'Everyday conversation, questions and explanations.',
    requiredContext: null,
    needsVision: false,
  },
  {
    id: 'coding',
    label: 'Coding',
    description: 'Write, debug or explain code.',
    requiredContext: 8_000,
    needsVision: false,
    needsReasoning: true,
  },
  {
    id: 'reasoning',
    label: 'Reasoning',
    description: 'Logical and multi-step problem solving.',
    requiredContext: 16_000,
    needsVision: false,
    needsReasoning: true,
  },
  {
    id: 'mathematics',
    label: 'Mathematics',
    description: 'Arithmetic and quantitative problems.',
    requiredContext: 16_000,
    needsVision: false,
    needsReasoning: true,
  },
  {
    id: 'summarisation',
    label: 'Summarisation',
    description: 'Condense long text or documents.',
    requiredContext: 32_000,
    needsVision: false,
  },
  {
    id: 'translation',
    label: 'Translation',
    description: 'Translate text between languages.',
    requiredContext: null,
    needsVision: false,
  },
  {
    id: 'research',
    label: 'Research',
    description: 'Long documents, extraction and research assistance.',
    requiredContext: 32_000,
    needsVision: false,
  },
  {
    id: 'document-qa',
    label: 'Document Q&A',
    description: 'Answer using retrieved document passages. Requires document context support.',
    requiredContext: 8_000,
    needsVision: false,
    needsDocument: true,
  },
  {
    id: 'document-summary',
    label: 'Document summary',
    description:
      'Summarize every indexed section of uploaded documents. Large documents use staged coverage; requires document context support.',
    requiredContext: 32_000,
    needsVision: false,
    needsDocument: true,
  },
  {
    id: 'data-analysis',
    label: 'Data analysis',
    description: 'Interpret tables, datasets, structured data and quantitative evidence.',
    requiredContext: 16_000,
    needsVision: false,
    needsReasoning: true,
  },
  {
    id: 'long-form-writing',
    label: 'Long-form writing',
    description: 'Write structured long articles or reports with a larger output budget.',
    requiredContext: 16_000,
    needsVision: false,
    minOutputTokens: 2_048,
  },
  {
    id: 'audio-transcription',
    label: 'Audio transcription',
    description: 'Transcribe audio in the Audio workspace. Chat models do not accept raw audio.',
    requiredContext: null,
    needsVision: false,
  },
  {
    id: 'speech-generation',
    label: 'Speech generation',
    description: 'Generate speech in the Audio workspace. Chat models do not produce audio.',
    requiredContext: null,
    needsVision: false,
  },
  {
    id: 'vision',
    label: 'Vision',
    description: 'Understand an attached image. Requires a vision model.',
    requiredContext: null,
    needsVision: true,
  },
  {
    id: 'fast-response',
    label: 'Fast response',
    description: 'Prefer the quickest known option: local where installed, otherwise hosted.',
    requiredContext: null,
    needsVision: false,
    needsFast: true,
  },
  {
    id: 'local-only',
    label: 'Local-only',
    description: 'Use only a model already installed in this browser. Nothing leaves the device.',
    requiredContext: null,
    needsVision: false,
    needsLocal: true,
  },
  {
    id: 'image-generation',
    label: 'Image generation',
    description: 'Generate an image. Uses Image Studio (separate from chat).',
    requiredContext: null,
    needsVision: false,
  },
];

export const DEFAULT_TASK: TaskId = 'general';

export function taskOption(id: string | null | undefined): TaskOption {
  return TASK_OPTIONS.find((item) => item.id === id) ?? TASK_OPTIONS[0];
}

/**
 * Lightweight, transparent keyword heuristic. This is best-effort only and
 * never claims accurate semantic classification; the user's explicit
 * selection always wins.
 */
export function suggestTask(prompt: string): TaskId | null {
  const text = prompt.toLowerCase();
  if (!text.trim()) return null;
  if (/\b(image|picture|photo|visual|see this)\b/.test(text)) return 'vision';
  if (/\b(translate|translation)\b/.test(text)) return 'translation';
  if (/\b(summari[sz]e|summary|tl;dr|condense)\b/.test(text)) return 'summarisation';
  if (/\b(transcribe|transcription)\b/.test(text)) return 'audio-transcription';
  if (/\b(text to speech|speech|read aloud)\b/.test(text)) return 'speech-generation';
  if (/\b(research|references|citations|sources|extract|key points)\b/.test(text)) return 'research';
  if (/\b(data analysis|analy[sz]e (?:data|dataset|csv|table)|dataset|csv|spreadsheet|statistics)\b/.test(text)) {
    return 'data-analysis';
  }
  if (/\b(code|function|class|def |print\(|debug|traceback|exception|implement|algorithm)\b/.test(text)) {
    return 'coding';
  }
  if (/\b(\d+\s*[+\-*/=]\s*\d+|solve|calculate|equation|math)\b/.test(text)) return 'mathematics';
  if (/\b(long-form|write an? (?:article|essay|report)|blog post|whitepaper)\b/.test(text)) {
    return 'long-form-writing';
  }
  if (/\b(because|therefore|implies|step by step|reasoning)\b/.test(text)) return 'reasoning';
  if (/\b(quick|fast|short answer|brief)\b/.test(text)) return 'fast-response';
  return null;
}

/* ------------------------------------------------------------------ */
/* Capability profiles                                                 */
/* ------------------------------------------------------------------ */

export type VerificationState =
  | 'provider-verified'
  | 'runtime-verified'
  | 'declared'
  | 'unknown';

export type ExecutionKind = 'hosted' | 'local' | 'image';

export type LocalReadiness =
  | 'installable-candidate'
  | 'installed'
  | 'runtime-ready'
  | 'loaded';

export interface CostEvidence {
  /** Known cost per token when reliable pricing metadata exists; null = unknown. */
  perToken: number | null;
  /** Epoch ms when the pricing metadata was last refreshed; null = unknown. */
  refreshedAt: number | null;
}

export interface CapabilityProfile {
  id: string;
  label: string;
  provider: string;
  execution: ExecutionKind;
  verification: VerificationState;
  vision: boolean;
  documentContext: boolean;
  streaming: boolean;
  contextLimit: number | null;
  maxOutputTokens: number | null;
  freeTier: boolean;
  cost: CostEvidence;
  /** True when the model is flagged unavailable by the existing lifecycle. */
  unavailable: boolean;
  /** Verified per-model reasoning control, when declared by generation metadata. */
  reasoning: boolean;
  localReadiness: LocalReadiness | null;
  localInstallId: string | null;
  quantizations: string[];
  restrictions: string[];
  /** Distinguishes curated, discovered hosted and browser-local models. */
  source?: 'curated' | 'discovered' | 'local' | 'hosted';
}

export function verificationLabel(state: VerificationState): string {
  switch (state) {
    case 'provider-verified':
      return 'Provider verified';
    case 'runtime-verified':
      return 'Runtime verified';
    case 'declared':
      return 'Declared (unverified)';
    default:
      return 'Unknown';
  }
}

function verificationOf(model: ModelInfo): VerificationState {
  if (model.status === 'INFERENCE_VERIFIED' || model.inference_verified) {
    // A successful operator inference check in the real engine is runtime
    // evidence for hosted models; for browser-local models it is likewise
    // runtime-tested.
    return 'runtime-verified';
  }
  if (model.status === 'MODEL_VERIFIED' || model.verification_status === 'verified') {
    return 'provider-verified';
  }
  if (
    model.status === 'CONFIGURED_UNVERIFIED' ||
    model.verification_status === 'unverified' ||
    model.status === 'LOCAL_READY' ||
    model.verification_status === 'installed'
  ) {
    return 'declared';
  }
  if (isLocalModelId(model.id)) return 'declared';
  return 'unknown';
}

/**
 * Build a capability profile from the existing catalogue entry. Unknown
 * metadata stays unknown (null) — nothing is invented here.
 */
export function toCapabilityProfile(model: ModelInfo, options?: {
  installs?: LocalInstall[];
  loadedId?: string | null;
  hasWebGPU?: boolean | null;
}): CapabilityProfile {
  const isLocal = isLocalModelId(model.id);
  const install = options?.installs?.find((item) => item.id === model.id) ?? null;
  const loaded = options?.loadedId === model.id;
  const builtinLocal = model.id === 'dk_delta' || model.id === 'local:qwen2.5-0.5b-instruct';

  let readiness: LocalReadiness | null = null;
  if (isLocal) {
    if (loaded) readiness = 'loaded';
    else if (builtinLocal || install) readiness = 'runtime-ready';
    else if (model.id.startsWith('local:')) readiness = 'installed';
  }

  const source: CapabilityProfile['source'] = isLocal
    ? 'local'
    : model.provider === 'huggingface' || model.id.startsWith('hf:')
      ? 'discovered'
      : model.id.startsWith('dk_')
        ? 'curated'
        : 'hosted';

  const cost: CostEvidence =
    (model as ModelInfo & { cost_per_token?: number | null }).cost_per_token != null
      ? {
          perToken: (model as ModelInfo & { cost_per_token?: number | null }).cost_per_token ?? null,
          refreshedAt:
            (model as ModelInfo & { cost_refreshed_at?: number | null }).cost_refreshed_at ?? null,
        }
      : { perToken: null, refreshedAt: null };

  return {
    id: model.id,
    label: model.label,
    provider: model.provider,
    execution: isLocal ? 'local' : 'hosted',
    verification: verificationOf(model),
    vision: Boolean(model.vision),
    documentContext:
      (model as ModelInfo & { document_context?: boolean }).document_context ??
      !isLocal,
    streaming: Boolean(model.streaming),
    contextLimit: model.context_window && model.context_window > 0 ? model.context_window : null,
    maxOutputTokens:
      model.max_output_tokens && model.max_output_tokens > 0 ? model.max_output_tokens : null,
    freeTier: Boolean(model.free_tier),
    cost,
    unavailable: model.status === 'UNAVAILABLE' || model.verification_status === 'unavailable',
    reasoning: Boolean(model.generation?.reasoning_supported),
    localReadiness: readiness,
    localInstallId: install?.id ?? (isLocal ? model.id : null),
    quantizations: install ? [install.quantization] : [],
    restrictions: model.status_reason ? [model.status_reason] : [],
    source,
  };
}

/* ------------------------------------------------------------------ */
/* Preferences and scoring                                             */
/* ------------------------------------------------------------------ */

export type ExecutionPreference = 'balanced' | 'local-only' | 'hosted' | 'privacy-first';
export type CostPreference =
  | 'lowest'
  | 'fastest'
  | 'local-only'
  | 'hosted preferred'
  | 'balanced'
  | 'manual';

export const RECOMMENDATION_WEIGHTS = {
  taskCapability: 0.25,
  verification: 0.2,
  contextSuitability: 0.15,
  executionMode: 0.15,
  hardwareCompatibility: 0.1,
  cost: 0.1,
  speedEvidence: 0.05,
} as const;

export type RecommendationWeights = typeof RECOMMENDATION_WEIGHTS;

export interface RecommendationOptions {
  task: TaskId;
  executionPreference: ExecutionPreference;
  costPreference: CostPreference;
  /** True only when the user has explicitly opted into automatic selection. */
  automaticSelection: boolean;
  /** Current manual selection. Always wins; recommendations never override it silently. */
  currentModelId: string | null;
  /** Installed browser-local inventory (client-side only). */
  installs?: LocalInstall[];
  /** Device assessment from Phase 6, or null while it loads. */
  device?: DeviceCapabilities | null;
  loadedLocalId?: string | null;
  /** Measured local benchmarks available on this device, keyed by model id. */
  benchmarks?: Record<string, { tokensPerSecond: number | null }>;
  /** Caller-known minimum context (e.g. current conversation size). */
  requiredContext?: number | null;
  weights?: Partial<RecommendationWeights>;
}

export interface ScoredCandidate {
  profile: CapabilityProfile;
  score: number; // 0..1 weighted heuristic, not a quality benchmark
  factors: Record<keyof RecommendationWeights, number>;
  reasons: string[];
  limitations: string[];
}

export interface Recommendation {
  task: TaskOption;
  recommended: ScoredCandidate | null;
  alternatives: ScoredCandidate[];
  /** Human-readable explanation of why this model was recommended. */
  explanation: string;
  limitations: string[];
  confidence: 'low' | 'medium' | 'high' | 'none';
  weights: RecommendationWeights;
  excluded: { profile: CapabilityProfile; reason: string }[];
  generatedAt: number;
}

const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

function verificationScore(state: VerificationState): number {
  if (state === 'runtime-verified') return 1;
  if (state === 'provider-verified') return 0.85;
  if (state === 'declared') return 0.4;
  return 0.2;
}

function contextScore(profile: CapabilityProfile, needed: number | null): number {
  if (needed === null) {
    // No known requirement: a larger known window is mildly better, unknown is neutral.
    if (profile.contextLimit === null) return 0.5;
    return clamp01(0.5 + Math.min(profile.contextLimit, 128_000) / 128_000 / 2);
  }
  if (profile.contextLimit === null) return 0.5;
  if (profile.contextLimit >= needed) return 1;
  const ratio = profile.contextLimit / needed;
  if (ratio >= 0.75) return 0.7;
  if (ratio >= 0.5) return 0.4;
  return 0.1;
}

function executionScore(
  profile: CapabilityProfile,
  preference: ExecutionPreference,
  task: TaskOption,
): number {
  const wantsLocal = preference === 'local-only' || preference === 'privacy-first' || task.needsLocal;
  if (wantsLocal) return profile.execution === 'local' ? 1 : 0;
  if (preference === 'hosted') return profile.execution === 'local' ? 0.6 : 1;
  return profile.execution === 'local' ? 0.8 : 1;
}

function hardwareScore(
  profile: CapabilityProfile,
  device: DeviceCapabilities | null | undefined,
  installs: LocalInstall[] | undefined,
): number {
  if (profile.execution !== 'local') return 0.5; // neutral for hosted
  if (!device) return 0.5; // unknown while assessment runs
  const install = installs?.find((item) => item.id === profile.id) ?? null;
  const bytes = install?.downloadBytes ?? null;
  if (bytes === null) {
    // Built-in Qwen: runtime verified by Phase 3-6.2; treat as fit unless the
    // browser plainly cannot run workers/WASM.
    return device.workerAvailable && (device.webgpuAvailable || device.wasmAvailable) ? 0.9 : 0.3;
  }
  const fit = assessModelFit(bytes, device);
  if (fit.verdict === 'compatible' || fit.verdict === 'tight') return 1;
  if (fit.verdict === 'insufficient') return 0.2;
  if (fit.verdict === 'unknown') return 0.5;
  return 0.1;
}

function speedScore(
  profile: CapabilityProfile,
  benchmarks: Record<string, { tokensPerSecond: number | null }> | undefined,
): number {
  const measured = benchmarks?.[profile.id]?.tokensPerSecond;
  if (typeof measured === 'number' && measured > 0) {
    // Evidence-based, capped; never a claim about hosted latency.
    return clamp01(measured / 60);
  }
  return 0.5; // unknown is neutral
}

function costScore(
  profile: CapabilityProfile,
  preference: CostPreference,
  knownCosts: number[],
): number {
  if (preference === 'balanced' || preference === 'manual' || preference === 'fastest') {
    return 0.5;
  }
  if (profile.execution === 'local') {
    // Local inference makes no paid call; that is a fact, not an invented price.
    return 1;
  }
  if (profile.freeTier) return 1;
  if (profile.cost.perToken === null) return 0.5; // unknown ≠ free
  if (!knownCosts.length) return 0.5;
  const average = knownCosts.reduce((sum, value) => sum + value, 0) / knownCosts.length;
  if (!(average > 0)) return 0.5;
  return clamp01(1 - profile.cost.perToken / (2 * average));
}

function taskCapabilityScore(profile: CapabilityProfile, task: TaskOption): number {
  // The catalogue does not declare per-task answer quality. We score only
  // hard capability evidence: vision, declared reasoning controls and speed.
  if (task.needsVision) return profile.vision ? 1 : 0;
  if (task.needsReasoning) return profile.reasoning ? 1 : 0.55;
  if (task.id === 'fast-response') return 0.8;
  return 0.6;
}

function confidenceFor(
  top: ScoredCandidate | undefined,
  excludedCount: number,
): Recommendation['confidence'] {
  if (!top) return 'none';
  const strong = Object.values(top.factors).filter((value) => value >= 0.75).length;
  const verified =
    top.profile.verification === 'provider-verified' ||
    top.profile.verification === 'runtime-verified';
  if (strong >= 4 && verified) return 'high';
  if (strong >= 2 || verified) return 'medium';
  return excludedCount > 0 ? 'low' : 'low';
}

/**
 * Deterministic recommendation. Pure function over metadata already on the
 * client; makes no network calls and never mutates the user's selection.
 */
export function recommendModels(
  models: ModelInfo[],
  options: RecommendationOptions,
): Recommendation {
  const task = taskOption(options.task);
  const weights: RecommendationWeights = { ...RECOMMENDATION_WEIGHTS, ...(options.weights ?? {}) };
  const profiles = models.map((model) =>
    toCapabilityProfile(model, {
      installs: options.installs,
      loadedId: options.loadedLocalId ?? null,
      hasWebGPU: options.device?.webgpuAvailable ?? null,
    }),
  );
  const installIds = new Set((options.installs ?? []).map((item) => item.id));
  const neededContext = options.requiredContext ?? task.requiredContext;
  const wantsLocalOnly =
    options.executionPreference === 'local-only' ||
    options.costPreference === 'local-only' ||
    task.needsLocal;

  const knownCosts = profiles
    .map((profile) => profile.cost.perToken)
    .filter((value): value is number => typeof value === 'number');

  const scored: ScoredCandidate[] = [];
  const excluded: Recommendation['excluded'] = [];

  for (const profile of profiles) {
    let excludedReason: string | null = null;
    if (profile.unavailable) excludedReason = 'Marked unavailable by the existing lifecycle.';
    else if (task.id === 'image-generation')
      excludedReason = 'Image generation uses Image Studio, not a chat model.';
    else if (task.id === 'audio-transcription' || task.id === 'speech-generation')
      excludedReason = 'Audio tasks use the Audio workspace, not a chat model.';
    else if (task.needsVision && !profile.vision)
      excludedReason = 'This task needs verified image input, which this model does not declare.';
    else if (task.needsDocument && !profile.documentContext)
      excludedReason = 'This task needs document context support, which this model does not declare.';
    else if (
      profile.execution === 'local' &&
      (profile.id === 'dk_delta' || profile.contextLimit !== null && profile.contextLimit <= 4_096) &&
      (task.needsReasoning ||
        task.minOutputTokens !== undefined ||
        task.id === 'document-summary' ||
        task.id === 'summarisation' ||
        task.id === 'research' ||
        task.id === 'data-analysis' ||
        task.id === 'long-form-writing')
    )
      excludedReason =
        'dk_delta is a lightweight local model (about 4K context, 256 output tokens) and is not suitable for complex reasoning, long output or large documents.';
    else if (
      task.minOutputTokens !== undefined &&
      profile.maxOutputTokens !== null &&
      profile.maxOutputTokens < task.minOutputTokens
    )
      excludedReason = `Known output limit (${profile.maxOutputTokens}) is below the ${task.minOutputTokens} tokens this task needs.`;
    else if (wantsLocalOnly && profile.execution !== 'local')
      excludedReason = 'Local-only was requested; hosted models are excluded.';
    else if (
      profile.execution === 'local' &&
      !installIds.has(profile.id) &&
      profile.localReadiness !== 'runtime-ready' &&
      profile.localReadiness !== 'loaded' &&
      profile.id !== 'local:qwen2.5-0.5b-instruct' &&
      profile.id !== 'dk_delta'
    ) {
      // An installed-inventory model that is no longer installed must not be
      // presented as executable. The built-in dk_delta entry is always present.
      excludedReason = 'Not installed in this browser.';
    } else if (
      neededContext !== null &&
      profile.contextLimit !== null &&
      profile.contextLimit < neededContext
    ) {
      excludedReason = `Known context limit (${profile.contextLimit}) is below the ${neededContext} this task needs.`;
    }

    if (excludedReason) {
      excluded.push({ profile, reason: excludedReason });
      continue;
    }

    const factors: ScoredCandidate['factors'] = {
      taskCapability: taskCapabilityScore(profile, task),
      verification: verificationScore(profile.verification),
      contextSuitability: contextScore(profile, neededContext),
      executionMode: executionScore(profile, options.executionPreference, task),
      hardwareCompatibility: hardwareScore(profile, options.device, options.installs),
      cost: costScore(profile, options.costPreference, knownCosts),
      speedEvidence: speedScore(profile, options.benchmarks),
    };
    const score = clamp01(
      weights.taskCapability * factors.taskCapability +
        weights.verification * factors.verification +
        weights.contextSuitability * factors.contextSuitability +
        weights.executionMode * factors.executionMode +
        weights.hardwareCompatibility * factors.hardwareCompatibility +
        weights.cost * factors.cost +
        weights.speedEvidence * factors.speedEvidence,
    );

    const reasons: string[] = [];
    const limitations: string[] = [...profile.restrictions];
    if (task.needsVision && profile.vision) reasons.push('Supports the requested image input.');
    if (profile.execution === 'local' && profile.localReadiness === 'runtime-ready') {
      reasons.push('Already installed and compatible with this browser.');
    }
    if (profile.execution === 'local' && profile.localReadiness === 'loaded') {
      reasons.push('Currently loaded in this browser.');
    }
    if (profile.contextLimit !== null) {
      reasons.push(`Known context capacity: ${profile.contextLimit.toLocaleString()} tokens.`);
    } else {
      limitations.push('Context limit is not declared for this model.');
    }
    if (task.needsReasoning && profile.reasoning) {
      reasons.push('Declares model-specific reasoning controls for complex tasks.');
    } else if (task.needsReasoning && profile.execution !== 'local') {
      limitations.push('No verified per-model reasoning control is declared.');
    }
    if (profile.id === 'dk_delta') {
      limitations.push('Lightweight local model: about 4K context, 256 output tokens; not for complex reasoning or large documents.');
    }
    if (profile.verification === 'provider-verified') {
      reasons.push('Provider metadata confirms the model id.');
    } else if (profile.verification === 'runtime-verified') {
      reasons.push('Successfully tested in its execution engine.');
    } else if (profile.verification === 'declared') {
      limitations.push('Capabilities are declared by metadata only; not independently verified.');
    } else {
      limitations.push('Verification state is unknown.');
    }
    if (profile.execution === 'local') reasons.push('Runs in this browser; prompts stay on the device.');
    if (profile.freeTier && profile.execution !== 'local') reasons.push('Free tier declared by the provider.');
    if (
      profile.cost.perToken !== null &&
      profile.cost.perToken !== undefined
    ) {
      reasons.push('Known pricing metadata is available.');
    } else if (profile.execution !== 'local' && !profile.freeTier) {
      limitations.push('Pricing is unknown; unknown is not treated as free.');
    }
    if (profile.localReadiness === 'installable-candidate') {
      limitations.push('Installable candidate; not installed yet, so not immediately executable.');
    }

    scored.push({ profile, score, factors, reasons, limitations });
  }

  scored.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    // Deterministic tie-break: verification, then id. Never popularity.
    const diff = verificationScore(b.profile.verification) - verificationScore(a.profile.verification);
    if (diff !== 0) return diff;
    return a.profile.id.localeCompare(b.profile.id);
  });

  const top = scored[0] ?? null;
  const alternatives = scored.slice(1, 4);
  let explanation: string;
  let limitations: string[];

  if (task.id === 'image-generation') {
    explanation = 'Image generation uses Image Studio, a separate path. Select any model manually, or open Image Studio from the sidebar.';
    limitations = ['Chat models cannot generate images.'];
  } else if (task.id === 'audio-transcription' || task.id === 'speech-generation') {
    explanation =
      task.id === 'audio-transcription'
        ? 'Transcription uses the separate Audio workspace. Chat model selection is unchanged.'
        : 'Speech generation uses the separate Audio workspace or the Speak action on a message. Chat model selection is unchanged.';
    limitations = ['Chat models do not handle raw audio input or speech output.'];
  } else if (top) {
    const source = top.profile.source ? `, ${top.profile.source}` : '';
    explanation =
      `Recommended for “${task.label}”: ${displayModelName(top.profile.label)} (${top.profile.provider}${source}). ${top.reasons.join(' ')}`;
    limitations = top.limitations;
  } else {
    explanation =
      `No executable model matches “${task.label}” under the current preferences. Adjust the task or execution preference, or select any model manually.`;
    limitations = ['No compatible models found for the selected task.'];
  }

  return {
    task,
    recommended: top,
    alternatives,
    explanation,
    limitations: limitations ?? top?.limitations ?? ['No compatible models found for the selected task.'],
    confidence: confidenceFor(top ?? undefined, excluded.length),
    weights,
    excluded,
    generatedAt: Date.now(),
  };
}

/**
 * Whether automatic selection may switch the current model to the
 * recommendation. Deliberately conservative: opt-in only, never mid-stream,
 * never from a local model to a hosted one.
 */
export function mayAutoSelect(input: {
  automaticSelection: boolean;
  currentModelId: string | null;
  recommendedId: string | null;
  streaming: boolean;
  userManuallyChose: boolean;
}): boolean {
  if (!input.automaticSelection) return false;
  if (input.streaming) return false;
  if (!input.recommendedId) return false;
  if (input.recommendedId === input.currentModelId) return false;
  if (input.userManuallyChose) return false;
  const currentIsLocal = isLocalModelId(input.currentModelId);
  const recommendedIsLocal = isLocalModelId(input.recommendedId);
  if (currentIsLocal && !recommendedIsLocal) return false; // never local → hosted
  return true;
}

/* ------------------------------------------------------------------ */
/* Local benchmark records (device-local, no conversation content)     */
/* ------------------------------------------------------------------ */

export interface BenchmarkRecord {
  modelId: string;
  task: TaskId;
  /** Time to first token in ms, when genuinely measured. */
  timeToFirstTokenMs: number | null;
  /** Tokens per second over the measured run, when genuinely measured. */
  tokensPerSecond: number | null;
  totalDurationMs: number | null;
  loadTimeMs: number | null;
  backend: string | null;
  deviceClass: string | null;
  promptTokens: number | null;
  outputTokens: number | null;
  outputChars: number | null;
  measuredAt: number;
  /** Short deterministic synthetic prompt label — never user content. */
  probe: string;
}

export const BENCHMARK_KEY = 'emberline.benchmarks.v1';
export const MAX_BENCHMARK_RECORDS = 60;

export function loadBenchmarks(storage?: Storage): BenchmarkRecord[] {
  const store =
    storage ?? (typeof window !== 'undefined' ? window.localStorage : null);
  if (!store) return [];
  try {
    const parsed = JSON.parse(store.getItem(BENCHMARK_KEY) || '[]') as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is BenchmarkRecord =>
        Boolean(item && typeof item === 'object' && typeof (item as BenchmarkRecord).modelId === 'string'),
    );
  } catch {
    return [];
  }
}

export function saveBenchmark(record: BenchmarkRecord, storage?: Storage): BenchmarkRecord[] {
  const store =
    storage ?? (typeof window !== 'undefined' ? window.localStorage : null);
  const next = [record, ...loadBenchmarks(storage ?? undefined)].slice(0, MAX_BENCHMARK_RECORDS);
  if (store) {
    try {
      store.setItem(BENCHMARK_KEY, JSON.stringify(next));
    } catch {
      /* storage is best-effort */
    }
  }
  return next;
}

export function clearBenchmarks(storage?: Storage): void {
  const store =
    storage ?? (typeof window !== 'undefined' ? window.localStorage : null);
  try {
    store?.removeItem(BENCHMARK_KEY);
  } catch {
    /* ignore */
  }
}

/** Latest measured throughput per model, for the speed-evidence factor. */
export function latestThroughput(
  records: BenchmarkRecord[],
): Record<string, { tokensPerSecond: number | null }> {
  const out: Record<string, { tokensPerSecond: number | null }> = {};
  for (const record of records) {
    if (out[record.modelId]) continue;
    out[record.modelId] = { tokensPerSecond: record.tokensPerSecond };
  }
  return out;
}

/** Deterministic synthetic probes. No user content, no external calls. */
export const BENCHMARK_PROBES: readonly { id: string; prompt: string }[] = [
  { id: 'probe-greeting', prompt: 'Reply with the single word: ready' },
  { id: 'probe-count', prompt: 'Count from 1 to 10, separated by commas, then stop.' },
];
