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
  if (model.id.startsWith('local:')) return 'local runtime';
  return 'unverified';
}

/** One line of confirmed selector metadata. Missing values stay missing. */
export function modelSummary(model: ModelInfo): string {
  const parts: string[] = [];
  if (model.provider) parts.push(model.provider);
  if (model.execution_mode && model.execution_mode !== 'cloud') parts.push(model.execution_mode);
  parts.push(verificationShort(model));
  if (model.vision) parts.push('vision');
  const context = formatContext(model.context_window);
  if (context) parts.push(context);
  return parts.join(' · ');
}
