/** Installed browser model records and cache management. */

import type { ModelInfo } from '../types';
import {
  DK_DELTA_ID,
  DK_DELTA_MODEL_INFO,
  LOCAL_MODEL_CACHE_NAME,
  LOCAL_MODEL_ID,
  LOCAL_MODEL_INFO,
  LOCAL_MODEL_SPEC,
} from './model-config';
import type { LocalModelSpec } from './types';

export interface LocalInstall {
  id: string;
  repo: string;
  displayName: string;
  revision: string;
  quantization: string;
  architecture: string | null;
  contextWindow: number;
  maxNewTokens: number;
  runtimeFormat: 'onnx';
  requiredFiles: string[];
  artifacts: { path: string; size_bytes: number }[];
  downloadBytes: number;
  installedAt: number;
  lastUsedAt: number;
  lastDevice: 'webgpu' | 'wasm' | null;
  compatibility: 'LOCAL_READY';
}

export interface CachedArtifact {
  key: string;
  url: string;
  repo: string | null;
  revision: string | null;
  bytes: number | null;
}

export const LOCAL_INSTALLS_KEY = 'emberline.local.installs.v1';
const SHA = /^[a-f0-9]{40}$/;
const REPO = /^[A-Za-z0-9][A-Za-z0-9._-]{0,95}\/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$/;

function storageOf(storage?: Storage): Storage | null {
  if (storage) return storage;
  if (typeof window === 'undefined') return null;
  return window.localStorage;
}

export function validInstall(value: unknown): value is LocalInstall {
  if (!value || typeof value !== 'object') return false;
  const item = value as Partial<LocalInstall>;
  return Boolean(
    item &&
      typeof item.id === 'string' &&
      item.id.startsWith('local:') &&
      typeof item.repo === 'string' &&
      REPO.test(item.repo) &&
      typeof item.revision === 'string' &&
      SHA.test(item.revision) &&
      typeof item.quantization === 'string' &&
      item.quantization.length > 0 &&
      typeof item.installedAt === 'number' &&
      Number.isFinite(item.installedAt) &&
      item.runtimeFormat === 'onnx',
  );
}

export function loadInstalls(storage?: Storage): LocalInstall[] {
  const store = storageOf(storage);
  if (!store) return [];
  try {
    const parsed = JSON.parse(store.getItem(LOCAL_INSTALLS_KEY) || '[]') as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(validInstall);
  } catch {
    return [];
  }
}

export function saveInstalls(installs: LocalInstall[], storage?: Storage): boolean {
  const store = storageOf(storage);
  if (!store) return false;
  try {
    store.setItem(LOCAL_INSTALLS_KEY, JSON.stringify(installs));
    return true;
  } catch {
    return false;
  }
}

export function upsertInstall(installs: LocalInstall[], install: LocalInstall): LocalInstall[] {
  const next = installs.filter((item) => item.id !== install.id);
  return [install, ...next];
}

export function removeInstall(installs: LocalInstall[], id: string): LocalInstall[] {
  return installs.filter((item) => item.id !== id);
}

export function findInstall(installs: LocalInstall[], id: string | null | undefined): LocalInstall | null {
  if (!id) return null;
  return installs.find((item) => item.id === id) ?? null;
}

export function touchInstall(installs: LocalInstall[], id: string, device: 'webgpu' | 'wasm' | null): LocalInstall[] {
  const now = Date.now();
  return installs.map((item) =>
    item.id === id ? { ...item, lastUsedAt: now, lastDevice: device ?? item.lastDevice } : item,
  );
}

export function installSpec(install: LocalInstall): LocalModelSpec {
  return {
    id: install.id,
    repo: install.repo,
    revision: install.revision,
    quantization: install.quantization,
    displayName: install.displayName,
    contextWindow: install.contextWindow,
    maxNewTokens: install.maxNewTokens,
    architecture: install.architecture,
  };
}

/** Resolve a composer model id to its pinned runtime specification. */
export function specForModelId(
  id: string | null | undefined,
  installs?: LocalInstall[],
): LocalModelSpec | null {
  if (id === LOCAL_MODEL_ID || id === DK_DELTA_ID) return LOCAL_MODEL_SPEC;
  if (!id?.startsWith('local:')) return null;
  const install = findInstall(installs ?? loadInstalls(), id);
  return install ? installSpec(install) : null;
}

export function localModelInfo(install: LocalInstall): ModelInfo {
  return {
    id: install.id,
    label: `Local · ${install.displayName}`,
    provider: 'browser-local',
    vision: false,
    streaming: true,
    context_window: install.contextWindow,
    max_output_tokens: install.maxNewTokens,
    image_types: [],
    description: `${install.repo} at ${install.revision.slice(0, 12)}, ${install.quantization.toUpperCase()} ONNX, installed in this browser.`,
    free_tier: true,
    execution_mode: 'browser-local',
    verification_status: 'installed',
    status: 'LOCAL_READY',
    status_label: 'Installed locally',
  };
}

export function installedModelInfos(installs: LocalInstall[]): ModelInfo[] {
  const seen = new Set<string>();
  const infos: ModelInfo[] = [];
  for (const install of installs) {
    if (install.id === LOCAL_MODEL_ID || seen.has(install.id)) continue;
    seen.add(install.id);
    infos.push(localModelInfo(install));
  }
  return infos;
}

export function installedIds(installs: LocalInstall[]): string[] {
  return installs.map((item) => item.id);
}

export function isInstalled(installs: LocalInstall[], id: string): boolean {
  return installs.some((item) => item.id === id);
}

/** Total stored metadata size. Weight bytes live in the browser Cache API. */
export function installedBytes(installs: LocalInstall[]): number {
  return installs.reduce((total, item) => total + (Number.isFinite(item.downloadBytes) ? item.downloadBytes : 0), 0);
}

function cacheRepo(url: string): { repo: string | null; revision: string | null } {
  const match = /huggingface\.co\/([^/]+\/[^/]+)\/resolve\/([^/]+)\//.exec(url);
  if (!match) return { repo: null, revision: null };
  return { repo: decodeURIComponent(match[1]), revision: decodeURIComponent(match[2]) };
}

async function openTransformersCache(): Promise<Cache | null> {
  if (typeof caches === 'undefined') return null;
  try {
    return await caches.open(LOCAL_MODEL_CACHE_NAME);
  } catch {
    return null;
  }
}

export async function cachedArtifacts(): Promise<CachedArtifact[]> {
  const cache = await openTransformersCache();
  if (!cache) return [];
  try {
    const requests = await cache.keys();
    const artifacts: CachedArtifact[] = [];
    for (const request of requests.slice(0, 1_000)) {
      const url = request.url;
      if (!url.startsWith('https://huggingface.co/')) continue;
      const { repo, revision } = cacheRepo(url);
      let bytes: number | null = null;
      try {
        const response = await cache.match(request);
        const length = response?.headers.get('content-length');
        if (length && /^\d+$/.test(length)) bytes = Number(length);
      } catch {
        bytes = null;
      }
      artifacts.push({ key: url, url, repo, revision, bytes });
    }
    return artifacts;
  } catch {
    return [];
  }
}

export async function cachedBytesForRepo(repo: string): Promise<number> {
  const artifacts = await cachedArtifacts();
  return artifacts
    .filter((item) => item.repo === repo)
    .reduce((total, item) => total + (item.bytes ?? 0), 0);
}

/**
 * Delete only cache entries for one exact repository. Other app caches and
 * unrelated models, including the legacy Qwen path, are kept.
 */
export async function removeModelCache(repo: string): Promise<number> {
  const cache = await openTransformersCache();
  if (!cache) return 0;
  let removed = 0;
  try {
    for (const request of await cache.keys()) {
      if (cacheRepo(request.url).repo !== repo) continue;
      if (await cache.delete(request)) removed += 1;
    }
  } catch {
    return removed;
  }
  return removed;
}

export async function clearManagedModelCache(repos: string[]): Promise<number> {
  let removed = 0;
  for (const repo of new Set(repos)) removed += await removeModelCache(repo);
  return removed;
}

export function unregisteredArtifacts(
  artifacts: CachedArtifact[],
  installs: LocalInstall[],
): CachedArtifact[] {
  const registered = new Set(installs.map((item) => item.repo));
  return artifacts.filter(
    (item) =>
      item.repo !== null &&
      item.repo !== LOCAL_MODEL_SPEC.repo &&
      !registered.has(item.repo),
  );
}

export function revisionMismatch(
  install: LocalInstall,
  currentRevision: string | null,
): boolean {
  return Boolean(currentRevision && currentRevision !== install.revision);
}

export function formatInstalledDate(value: number): string {
  try {
    return new Date(value).toLocaleString();
  } catch {
    return 'Unknown';
  }
}

export { DK_DELTA_MODEL_INFO, LOCAL_MODEL_INFO };
