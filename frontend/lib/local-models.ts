/** Types and formatting for browser-local ONNX models. */

import type { LocalModelSpec } from './local-inference/types';

export type LocalCompatibility =
  | 'LOCAL_READY'
  | 'LOCAL_COMPATIBLE'
  | 'LOCAL_CANDIDATE'
  | 'UNSUPPORTED'
  | 'GATED'
  | 'UNKNOWN';

export interface LocalQuantization {
  name: string;
  file: string;
  size_bytes: number;
  download_bytes: number;
  runtime_dtype: string | null;
}

export interface LocalArtifact {
  path: string;
  size_bytes: number;
}

export interface LocalRequiredFile {
  path: string;
  size_bytes: number;
}

export interface LocalCatalogueModel {
  id: string;
  author: string;
  repository_url: string;
  downloads: number | null;
  likes: number | null;
  last_modified: string | null;
  licence: string | null;
  parameters: number | null;
  gated: boolean;
  task: string | null;
  revision: string | null;
  revision_short: string | null;
  architecture: string | null;
  model_type: string | null;
  context_length: number | null;
  quantizations: LocalQuantization[];
  download_bytes: number | null;
  required_files: LocalRequiredFile[];
  artifacts: LocalArtifact[];
  custom_code_required: boolean;
  compatibility: LocalCompatibility;
  installable: boolean;
  reasons: string[];
  warnings: string[];
  server_known?: boolean;
}

export interface LocalCatalogueResponse {
  items: LocalCatalogueModel[];
  next_cursor: string | null;
  page_size: number;
  filters: Record<string, string | number | null>;
  cached: boolean;
  source: string;
}

export interface LocalModelDetailResponse {
  model: LocalCatalogueModel;
  repository_url: string;
  revision: string | null;
  installable: boolean;
  verified_at: string;
  cached: boolean;
}

export interface LocalQuery {
  q?: string;
  architecture?: string;
  quantization?: string;
  compatibility?: string;
  maxSizeMb?: number;
  sort?: string;
  limit?: number;
}

export const LOCAL_ARCHITECTURES = [
  { value: '', label: 'Any architecture' },
  { value: 'llama', label: 'Llama' },
  { value: 'qwen2', label: 'Qwen 2' },
  { value: 'qwen3', label: 'Qwen 3' },
  { value: 'mistral', label: 'Mistral' },
  { value: 'mixtral', label: 'Mixtral' },
  { value: 'gemma', label: 'Gemma' },
  { value: 'gemma2', label: 'Gemma 2' },
  { value: 'gemma3_text', label: 'Gemma 3 text' },
  { value: 'phi3', label: 'Phi-3' },
  { value: 'phi', label: 'Phi' },
  { value: 'gpt2', label: 'GPT-2' },
  { value: 'opt', label: 'OPT' },
  { value: 'granite', label: 'Granite' },
  { value: 'smollm', label: 'SmolLM' },
] as const;

export const LOCAL_QUANTIZATIONS = [
  { value: '', label: 'Any quantization' },
  { value: 'q4f16', label: 'Q4F16 · 4-bit, fp16 compute' },
  { value: 'q4', label: 'Q4 · 4-bit' },
  { value: 'q8', label: 'Q8 · 8-bit' },
  { value: 'fp16', label: 'FP16 · 16-bit' },
  { value: 'fp32', label: 'FP32 · 32-bit' },
  { value: 'int8', label: 'INT8' },
  { value: 'bnb4', label: 'BNB4' },
] as const;

export const LOCAL_SIZE_RANGES = [
  { value: '', label: 'Any download size', megabytes: undefined },
  { value: '250', label: 'Up to 250 MB', megabytes: 250 },
  { value: '500', label: 'Up to 500 MB', megabytes: 500 },
  { value: '1000', label: 'Up to 1 GB', megabytes: 1000 },
  { value: '2000', label: 'Up to 2 GB', megabytes: 2000 },
  { value: '4000', label: 'Up to 4 GB', megabytes: 4000 },
] as const;

export const LOCAL_SORTS = [
  { value: 'downloads', label: 'Most downloaded' },
  { value: 'likes', label: 'Most liked' },
  { value: 'last_modified', label: 'Recently updated' },
  { value: 'size', label: 'Smallest first' },
] as const;

export const LOCAL_COMPATIBILITY = [
  { value: 'LOCAL_READY', label: 'Ready to install' },
  { value: 'LOCAL_COMPATIBLE', label: 'Compatible, unverified' },
  { value: 'LOCAL_CANDIDATE', label: 'Candidate' },
  { value: 'UNSUPPORTED', label: 'Unsupported' },
  { value: 'GATED', label: 'Gated' },
  { value: 'UNKNOWN', label: 'Unknown' },
] as const;

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined || value < 0) return 'Unknown';
  if (value < 1000) return `${value} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let size = value / 1000;
  let unit = 0;
  while (size >= 1000 && unit < units.length - 1) {
    size /= 1000;
    unit += 1;
  }
  return `${size >= 10 ? Math.round(size) : size.toFixed(1).replace(/\.0$/, '')} ${units[unit]}`;
}

export function formatRevision(revision: string | null | undefined): string | null {
  if (!revision) return null;
  return revision.slice(0, 12);
}

export function localCompatibilityTone(label: string): string {
  if (label === 'LOCAL_READY') return 'ready';
  if (label === 'LOCAL_COMPATIBLE') return 'discoverable';
  if (label === 'LOCAL_CANDIDATE') return 'local';
  if (label === 'GATED') return 'gated';
  if (label === 'UNSUPPORTED' || label === 'UNKNOWN') return 'unsupported';
  return 'unknown';
}

export function localCompatibilityLabel(label: string): string {
  return label.replace(/_/g, ' ');
}

export function installModelId(repo: string): string {
  return `local:${repo}`;
}

/** WASM does not support every WebGPU-oriented dtype. */
export function runtimeSupportsQuantization(name: string, hasWebGPU: boolean): boolean {
  if (hasWebGPU) return true;
  return new Set(['q8', 'int8', 'uint8', 'q4', 'q4f32', 'bnb4']).has(name);
}

export function bestQuantization(
  model: LocalCatalogueModel,
  hasWebGPU: boolean,
): LocalQuantization | null {
  return (
    model.quantizations.find((item) => item.runtime_dtype && runtimeSupportsQuantization(item.name, hasWebGPU)) ??
    null
  );
}

export function buildLocalSpec(
  model: LocalCatalogueModel,
  quantization?: LocalQuantization,
): LocalModelSpec | null {
  if (!model.installable || !model.revision || !model.architecture) return null;
  const chosen = quantization ?? model.quantizations[0];
  if (!chosen || !chosen.runtime_dtype) return null;
  return {
    id: installModelId(model.id),
    repo: model.id,
    revision: model.revision,
    quantization: chosen.name,
    displayName: model.id.split('/').slice(1).join('/') || model.id,
    contextWindow: Math.min(model.context_length ?? 4096, 32_768),
    maxNewTokens: 256,
    architecture: model.architecture,
  };
}

export function localModelPath(modelId: string): string {
  return `/api/v1/local-models/${modelId
    .split('/')
    .map((part) => encodeURIComponent(part))
    .join('/')}`;
}

export function localDownloadUrl(repo: string, revision: string, path: string): string {
  if (!revision || !path || path.includes('..') || path.startsWith('/')) {
    throw new Error('The model artifact path is not valid.');
  }
  const encodedPath = path.split('/').map(encodeURIComponent).join('/');
  return `https://huggingface.co/${repo}/resolve/${revision}/${encodedPath}`;
}
