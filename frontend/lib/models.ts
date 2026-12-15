import { isCuratedModelId } from './model-identity';
import type { ModelInfo } from './types';

export function formatContext(value: number | null | undefined): string | null {
  if (!value || value <= 0) return null;
  if (value >= 1_000_000) {
    const millions = value / 1_000_000;
    const text =
      millions >= 10 ? String(Math.round(millions)) : millions.toFixed(1).replace(/\.0$/, '');
    return `${text}M ctx`;
  }
  if (value >= 1000) return `${Math.round(value / 1000)}k ctx`;
  return `${value} ctx`;
}

/** Short verification wording for the compact model option list. */
export function verificationShort(model: ModelInfo): string {
  if (model.status === 'INFERENCE_VERIFIED') return 'inference verified';
  if (model.status === 'MODEL_VERIFIED') return 'verified';
  if (model.status === 'CONFIGURED_UNVERIFIED') return 'unverified';
  if (model.status === 'UNAVAILABLE') return 'unavailable';
  if (model.verification_status === 'verified') return 'verified';
  if (model.verification_status === 'unavailable') return 'unavailable';
  if (model.id.startsWith('local:') || model.id === 'dk_delta') return 'local runtime';
  return 'unverified';
}

/** One line of confirmed selector metadata. Missing values stay missing. */
export function modelSummary(model: ModelInfo): string {
  const parts: string[] = [];
  if (model.provider && !isCuratedModelId(model.id)) parts.push(model.provider);
  if (model.execution_mode && model.execution_mode !== 'cloud') parts.push(model.execution_mode);
  if (model.preview) parts.push('preview');
  parts.push(verificationShort(model));
  if (model.vision) parts.push('vision');
  const context = formatContext(model.context_window);
  if (context) parts.push(context);
  return parts.join(' · ');
}

/** Concise selector option text: providers stay in details/diagnostics. */
export function modelOptionLabel(model: ModelInfo): string {
  const parts = [model.label];
  if (model.vision) parts.push('vision');
  if (model.preview) parts.push('preview');
  if (isCuratedModelId(model.id)) {
    parts.push(verificationShort(model));
    return parts.join(' · ');
  }
  if (model.provider && !model.id.startsWith('local:')) parts.push(model.provider);
  parts.push(verificationShort(model));
  return parts.join(' · ');
}

/** Diagnostics view keeps the real provider/model visible. */
export function modelDetailsLine(model: ModelInfo): string {
  const underlying =
    model.underlying_model || model.provider_model_id || model.remote_id || model.provider;
  return `${model.label} · provider ${model.provider} · model ${underlying}`;
}
