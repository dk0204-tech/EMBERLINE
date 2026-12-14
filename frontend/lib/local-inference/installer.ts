/** Explicit download planner and install worker client. */

import { api } from '../api';
import { buildLocalSpec, type LocalCatalogueModel, type LocalQuantization } from '../local-models';
import { assessModelFit, type DeviceCapabilities, type ModelFit } from './device';
import {
  loadInstalls,
  removeModelCache,
  validInstall,
  type LocalInstall,
} from './inventory';
import type { LocalInstallProgress, LocalModelSpec } from './types';

export interface InstallPlan {
  spec: LocalModelSpec;
  quantization: LocalQuantization;
  downloadBytes: number;
  fit: ModelFit;
}

export interface InstallCallbacks {
  onProgress?: (progress: LocalInstallProgress) => void;
  onPhase?: (phase: 'verifying' | 'downloading' | 'checking') => void;
  signal?: AbortSignal;
}

const activeRepos = new Set<string>();
const SHA = /^[a-f0-9]{40}$/;

/** Pure preflight. No network, worker or browser storage is touched. */
export function planInstall(
  model: LocalCatalogueModel,
  capabilities: DeviceCapabilities,
  quantization?: LocalQuantization,
  installs = loadInstalls(),
  cachedBytes = 0,
): InstallPlan {
  if (!model.installable || model.compatibility !== 'LOCAL_READY') {
    throw new Error('This model is not verified ready for installation.');
  }
  if (!model.revision || !SHA.test(model.revision)) {
    throw new Error('A full immutable revision SHA is required before installation.');
  }
  const chosen = quantization ?? model.quantizations[0];
  if (!chosen || !chosen.runtime_dtype) {
    throw new Error('Choose an ONNX quantization that the runtime supports.');
  }
  if (
    !capabilities.webgpuAvailable &&
    !['q8', 'int8', 'uint8', 'q4', 'q4f32', 'bnb4'].includes(chosen.name)
  ) {
    throw new Error('This artifact needs WebGPU. Choose a WASM-compatible quantization instead.');
  }
  if (installs.some((item) => item.id === `local:${model.id}`)) {
    throw new Error('This model is already installed.');
  }
  const spec = buildLocalSpec(model, chosen);
  if (!spec) throw new Error('The model revision, architecture or quantization is incomplete.');
  const fit = assessModelFit(chosen.download_bytes, capabilities, { cachedBytes });
  if (!fit.installable) throw new Error(fit.reasons[0] || 'This device cannot install the model safely.');
  return { spec, quantization: chosen, downloadBytes: chosen.download_bytes, fit };
}

export function buildInstallRecord(
  plan: InstallPlan,
  model: LocalCatalogueModel,
  device: 'webgpu' | 'wasm',
  now = Date.now(),
): LocalInstall {
  const record: LocalInstall = {
    id: plan.spec.id,
    repo: model.id,
    displayName: plan.spec.displayName,
    revision: plan.spec.revision,
    quantization: plan.quantization.name,
    architecture: model.architecture,
    contextWindow: plan.spec.contextWindow,
    maxNewTokens: plan.spec.maxNewTokens,
    runtimeFormat: 'onnx',
    requiredFiles: model.required_files.map((file) => file.path),
    artifacts: model.artifacts.slice(0, 200),
    downloadBytes: plan.downloadBytes,
    installedAt: now,
    lastUsedAt: now,
    lastDevice: device,
    compatibility: 'LOCAL_READY',
  };
  if (!validInstall(record)) throw new Error('The installation record is incomplete.');
  return record;
}

function newRequestId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return `install-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Install one model after explicit user action. It checks the revision before
 * and after download, makes no automatic retry and never chooses another
 * artifact or revision.
 */
export async function installLocalModel(
  model: LocalCatalogueModel,
  quantization: LocalCatalogueModel['quantizations'][number] | undefined,
  capabilities: DeviceCapabilities,
  callbacks: InstallCallbacks = {},
): Promise<LocalInstall> {
  const installs = loadInstalls();
  const cachedBytes = await import('./inventory').then((module) => module.cachedBytesForRepo(model.id));
  const plan = planInstall(model, capabilities, quantization, installs, cachedBytes);
  if (activeRepos.has(model.id)) throw new Error('This model is already downloading in another tab action.');
  if (typeof Worker === 'undefined') throw new Error('This browser cannot run a model install worker.');
  activeRepos.add(model.id);

  try {
    callbacks.onPhase?.('verifying');
    const fresh = await api.localModel(model.id);
    if (fresh.model.revision !== plan.spec.revision) {
      throw new Error('The repository revision changed. Refresh the catalogue, review it, then install again.');
    }

    callbacks.onPhase?.('downloading');
    const requestId = newRequestId();
    const outcome = await new Promise<{ device: 'webgpu' | 'wasm' }>((resolve, reject) => {
      const created = new Worker(new URL('./install.worker.ts', import.meta.url), {
        type: 'module',
        name: 'emberline-local-install',
      });
      let settled = false;
      const finish = (error?: Error, device?: 'webgpu' | 'wasm') => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        callbacks.signal?.removeEventListener('abort', onAbort);
        created.terminate();
        if (error) reject(error);
        else resolve({ device: device ?? 'wasm' });
      };
      const onAbort = () => finish(new Error('The model download was cancelled.'));
      const timer = window.setTimeout(
        () => finish(new Error('The model install timed out. Check the connection and try again.')),
        30 * 60 * 1000,
      );
      callbacks.signal?.addEventListener('abort', onAbort, { once: true });
      if (callbacks.signal?.aborted) {
        finish(new Error('The model download was cancelled.'));
        return;
      }
      created.onerror = () => finish(new Error('The install worker stopped unexpectedly.'));
      created.onmessage = (event: MessageEvent) => {
        const message = event.data as {
          type: string;
          requestId?: string;
          progress?: number;
          file?: string;
          status?: LocalInstallProgress['status'];
          loaded?: number;
          total?: number;
          device?: 'webgpu' | 'wasm';
          message?: string;
        };
        if (message.type === 'progress' && message.requestId === requestId) {
          callbacks.onProgress?.({
            requestId,
            progress: Math.min(1, Math.max(0, message.progress ?? 0)),
            file: message.file,
            loaded: message.loaded,
            total: message.total,
            status: message.status ?? 'progress',
          });
          return;
        }
        if (message.type === 'installed' && message.requestId === requestId) {
          finish(undefined, message.device ?? 'wasm');
          return;
        }
        if (message.type === 'error' && message.requestId === requestId) {
          finish(new Error(message.message || 'The model could not be installed.'));
        }
      };
      created.postMessage({
        type: 'install',
        requestId,
        repo: plan.spec.repo,
        revision: plan.spec.revision,
        quantization: plan.quantization.name,
      });
    });

    callbacks.onPhase?.('checking');
    const after = await api.localModel(model.id);
    if (after.model.revision !== plan.spec.revision) {
      await removeModelCache(model.id);
      throw new Error('The revision changed during download. The incomplete model was removed; review it and retry.');
    }
    return buildInstallRecord(plan, model, outcome.device);
  } catch (error) {
    // Cleaning one exact repo is safe: it was not an installed model before
    // this action, and no other model or application cache is touched.
    await removeModelCache(model.id).catch(() => 0);
    throw error;
  } finally {
    activeRepos.delete(model.id);
  }
}

export function isInstalling(repo: string): boolean {
  return activeRepos.has(repo);
}
