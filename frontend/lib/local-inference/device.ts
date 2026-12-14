/**
 * Approximate, local-only browser hardware assessment.
 *
 * These estimates never leave the device. They use only signals the browser
 * exposes and deliberately keep a conservative memory budget.
 */

export type DeviceClass = 'LOW RESOURCE' | 'STANDARD' | 'HIGH RESOURCE' | 'UNKNOWN';
export type FitVerdict = 'compatible' | 'tight' | 'insufficient' | 'unknown';

export interface StorageEstimate {
  usageBytes: number;
  quotaBytes: number;
  availableBytes: number;
}

export interface DeviceCapabilities {
  webgpuAvailable: boolean;
  wasmAvailable: boolean;
  workerAvailable: boolean;
  deviceMemoryGb: number | null;
  hardwareConcurrency: number | null;
  storage: StorageEstimate | null;
  deviceClass: DeviceClass;
  memoryBudgetBytes: number;
  reasons: string[];
  approximate: true;
}

export interface ModelFit {
  verdict: FitVerdict;
  installable: boolean;
  downloadBytes: number;
  requiredMemoryBytes: number;
  availableStorageBytes: number | null;
  reasons: string[];
}

function boundedNumber(value: unknown, minimum: number, maximum: number): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= minimum && value <= maximum
    ? value
    : null;
}

/** A WebGPU adapter, not just the object, must be available. */
export async function adapterAvailable(): Promise<boolean> {
  if (typeof navigator === 'undefined') return false;
  const gpu = (navigator as Navigator & { gpu?: { requestAdapter?: () => Promise<unknown> } }).gpu;
  if (!gpu?.requestAdapter) return false;
  try {
    return Boolean(await gpu.requestAdapter());
  } catch {
    return false;
  }
}

export function wasmAvailable(): boolean {
  if (typeof WebAssembly === 'undefined') return false;
  try {
    return WebAssembly.validate(
      new Uint8Array([0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00]),
    );
  } catch {
    return false;
  }
}

export async function storageEstimate(): Promise<StorageEstimate | null> {
  if (typeof navigator === 'undefined' || !navigator.storage?.estimate) return null;
  try {
    const estimate = await navigator.storage.estimate();
    if (
      typeof estimate.usage !== 'number' ||
      typeof estimate.quota !== 'number' ||
      estimate.quota <= 0
    ) {
      return null;
    }
    return {
      usageBytes: Math.max(0, estimate.usage),
      quotaBytes: estimate.quota,
      availableBytes: Math.max(0, estimate.quota - estimate.usage),
    };
  } catch {
    return null;
  }
}

export function classifyDevice(
  deviceMemoryGb: number | null,
  cores: number | null,
): { deviceClass: DeviceClass; budgetBytes: number; reasons: string[] } {
  const reasons: string[] = [];
  if (deviceMemoryGb !== null) {
    const deviceClass: DeviceClass =
      deviceMemoryGb <= 4 ? 'LOW RESOURCE' : deviceMemoryGb <= 8 ? 'STANDARD' : 'HIGH RESOURCE';
    const cap = deviceClass === 'LOW RESOURCE' ? 2 : deviceClass === 'STANDARD' ? 4 : 8;
    // Leave memory for the rest of the tab and the operating system.
    const budget = Math.min(deviceMemoryGb * 1_000_000_000 * 0.55, cap * 1_000_000_000);
    reasons.push(`About ${deviceMemoryGb} GB of device memory is exposed.`);
    return { deviceClass, budgetBytes: budget, reasons };
  }
  if (cores !== null) {
    const deviceClass: DeviceClass =
      cores <= 4 ? 'LOW RESOURCE' : cores <= 8 ? 'STANDARD' : 'HIGH RESOURCE';
    const budget = deviceClass === 'LOW RESOURCE' ? 2 : deviceClass === 'STANDARD' ? 3 : 4;
    reasons.push(`${cores} logical CPU cores are exposed. Device memory is not available.`);
    return { deviceClass, budgetBytes: budget * 1_000_000_000, reasons };
  }
  reasons.push('This browser does not expose memory or CPU signals. A conservative estimate is used.');
  return { deviceClass: 'UNKNOWN', budgetBytes: 2_000_000_000, reasons };
}

export async function detectDeviceCapabilities(): Promise<DeviceCapabilities> {
  const [webgpu, storage] = await Promise.all([adapterAvailable(), storageEstimate()]);
  const nav = typeof navigator !== 'undefined' ? navigator : null;
  const memory = boundedNumber(
    (nav as (Navigator & { deviceMemory?: number }) | null)?.deviceMemory,
    0.25,
    128,
  );
  const cores = boundedNumber(nav?.hardwareConcurrency, 1, 256);
  const classification = classifyDevice(memory, cores);
  if (webgpu) classification.reasons.push('A WebGPU adapter is available.');
  else classification.reasons.push('No usable WebGPU adapter was found; WASM is the fallback.');
  return {
    webgpuAvailable: webgpu,
    wasmAvailable: wasmAvailable(),
    workerAvailable: typeof Worker !== 'undefined',
    deviceMemoryGb: memory,
    hardwareConcurrency: cores,
    storage,
    deviceClass: classification.deviceClass,
    memoryBudgetBytes: classification.budgetBytes,
    reasons: classification.reasons,
    approximate: true,
  };
}

/** Conservative working-memory estimate. It is not a benchmark. */
export function estimateRequiredMemory(downloadBytes: number): number {
  if (!Number.isFinite(downloadBytes) || downloadBytes <= 0) return 0;
  return Math.ceil(downloadBytes * 1.5 + 256_000_000);
}

export function assessModelFit(
  downloadBytes: number | null,
  capabilities: DeviceCapabilities,
  options: { cachedBytes?: number } = {},
): ModelFit {
  const reasons: string[] = [];
  const size = downloadBytes ?? 0;
  if (!capabilities.wasmAvailable && !capabilities.webgpuAvailable) {
    return {
      verdict: 'insufficient',
      installable: false,
      downloadBytes: size,
      requiredMemoryBytes: estimateRequiredMemory(size),
      availableStorageBytes: capabilities.storage?.availableBytes ?? null,
      reasons: ['This browser has neither WebAssembly nor WebGPU.'],
    };
  }
  if (!capabilities.workerAvailable) {
    return {
      verdict: 'insufficient',
      installable: false,
      downloadBytes: size,
      requiredMemoryBytes: estimateRequiredMemory(size),
      availableStorageBytes: capabilities.storage?.availableBytes ?? null,
      reasons: ['This browser cannot run a Web Worker.'],
    };
  }
  if (!size) {
    return {
      verdict: 'unknown',
      installable: false,
      downloadBytes: 0,
      requiredMemoryBytes: 0,
      availableStorageBytes: capabilities.storage?.availableBytes ?? null,
      reasons: ['The download size is not confirmed.'],
    };
  }

  const required = estimateRequiredMemory(size);
  const cached = Math.max(0, options.cachedBytes ?? 0);
  const downloadRemaining = Math.max(0, size - cached);
  const available = capabilities.storage?.availableBytes ?? null;
  if (available !== null && downloadRemaining > available) {
    return {
      verdict: 'insufficient',
      installable: false,
      downloadBytes: size,
      requiredMemoryBytes: required,
      availableStorageBytes: available,
      reasons: [
        `This model needs about ${Math.ceil(downloadRemaining / 1_000_000)} MB free, but the browser quota is smaller.`,
      ],
    };
  }
  if (required > capabilities.memoryBudgetBytes) {
    return {
      verdict: 'insufficient',
      installable: false,
      downloadBytes: size,
      requiredMemoryBytes: required,
      availableStorageBytes: available,
      reasons: [
        'The estimated runtime memory is above the conservative budget for this device.',
      ],
    };
  }
  if (!capabilities.webgpuAvailable) {
    reasons.push('WASM will be used. Generation will be slower than WebGPU.');
  }
  if (available !== null) {
    const ratio = downloadRemaining / Math.max(available, 1);
    if (ratio > 0.7) reasons.push('This download would use most of the available browser storage.');
  }
  const tight = required > capabilities.memoryBudgetBytes * 0.75;
  if (tight) reasons.push('The memory estimate is close to the device budget. Close other large tabs.');
  return {
    verdict: tight ? 'tight' : 'compatible',
    installable: true,
    downloadBytes: size,
    requiredMemoryBytes: required,
    availableStorageBytes: available,
    reasons: reasons.length ? reasons : ['The estimated memory and download fit this device.'],
  };
}

export function deviceClassName(label: DeviceClass): string {
  return label.replace(' RESOURCE', '');
}
