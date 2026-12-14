'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Cpu,
  Download,
  ExternalLink,
  HardDrive,
  RefreshCw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '@/lib/api';
import { brand } from '@/lib/brand';
import { BrandMark } from '@/components/shared/BrandMark';
import { formatCount, formatDate } from '@/lib/hub';
import {
  LOCAL_ARCHITECTURES,
  LOCAL_COMPATIBILITY,
  LOCAL_QUANTIZATIONS,
  LOCAL_SIZE_RANGES,
  LOCAL_SORTS,
  bestQuantization,
  formatBytes,
  formatRevision,
  localCompatibilityLabel,
  localCompatibilityTone,
  runtimeSupportsQuantization,
  type LocalCatalogueModel,
  type LocalModelDetailResponse,
  type LocalQuantization,
} from '@/lib/local-models';
import {
  assessModelFit,
  detectDeviceCapabilities,
  type DeviceCapabilities,
  type ModelFit,
} from '@/lib/local-inference/device';
import {
  cachedArtifacts,
  clearManagedModelCache,
  installedBytes,
  loadInstalls,
  removeModelCache,
  removeInstall,
  saveInstalls,
  unregisteredArtifacts,
  upsertInstall,
  type CachedArtifact,
  type LocalInstall,
} from '@/lib/local-inference/inventory';
import { disposeLocalModelClient } from '@/lib/local-inference/local-model-client';
import { installLocalModel, planInstall } from '@/lib/local-inference/installer';
import { LocalModelCard, LocalModelCardSkeleton } from './LocalModelCard';

interface Filters {
  architecture: string;
  quantization: string;
  size: string;
  compatibility: string;
  fit: string;
  sort: string;
}

const EMPTY_FILTERS: Filters = {
  architecture: '',
  quantization: '',
  size: '',
  compatibility: '',
  fit: '',
  sort: 'downloads',
};

type Tab = 'discover' | 'installed';

interface InstallState {
  repo: string;
  phase: 'verifying' | 'downloading' | 'checking';
  progress: number;
  file: string | null;
  error: string | null;
}

interface UpdateInfo {
  current: string | null;
  available: boolean;
  error: string | null;
}

function FilterSelect({
  label,
  value,
  onChange,
  options,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: readonly { value: string; label: string }[];
  placeholder: string;
}) {
  return (
    <label className="hub-filter">
      <span>{label}</span>
      <select className="input" value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">{placeholder}</option>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function Fact({ label, value }: { label: string; value: string | null }) {
  if (!value) return null;
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function HardwarePanel({ capabilities }: { capabilities: DeviceCapabilities | null }) {
  return (
    <section className="local-hardware" aria-labelledby="local-hardware-title">
      <div className="local-hardware-head">
        <div>
          <p className="eyebrow">This browser</p>
          <h2 id="local-hardware-title">
            {capabilities ? capabilities.deviceClass : 'Assessing device…'}
          </h2>
        </div>
        <span className="hub-pill">
          <Cpu size={12} /> Approximate, stays on this device
        </span>
      </div>
      {capabilities ? (
        <>
          <div className="local-hardware-grid">
            <div>
              <span>WebGPU</span>
              <strong>{capabilities.webgpuAvailable ? 'Adapter available' : 'Not available'}</strong>
            </div>
            <div>
              <span>WASM fallback</span>
              <strong>{capabilities.wasmAvailable ? 'Available' : 'Unavailable'}</strong>
            </div>
            <div>
              <span>Workers</span>
              <strong>{capabilities.workerAvailable ? 'Available' : 'Unavailable'}</strong>
            </div>
            <div>
              <span>Memory signal</span>
              <strong>
                {capabilities.deviceMemoryGb
                  ? `About ${capabilities.deviceMemoryGb} GB`
                  : `${capabilities.hardwareConcurrency ?? 'Unknown'} cores`}
              </strong>
            </div>
            <div>
              <span>Conservative budget</span>
              <strong>{formatBytes(capabilities.memoryBudgetBytes)}</strong>
            </div>
            <div>
              <span>Storage available</span>
              <strong>
                {capabilities.storage ? formatBytes(capabilities.storage.availableBytes) : 'Not exposed'}
              </strong>
            </div>
          </div>
          <p className="local-hardware-note">
            {capabilities.reasons.join(' ')} These estimates are not a benchmark and are never sent to
            the backend. Close other large tabs before loading a model.
          </p>
        </>
      ) : null}
    </section>
  );
}

function LocalModelDetailPanel({
  detail,
  loading,
  error,
  capabilities,
  installed,
  installState,
  onClose,
  onRetry,
  onInstall,
  onCancel,
}: {
  detail: LocalModelDetailResponse | null;
  loading: boolean;
  error: string | null;
  capabilities: DeviceCapabilities | null;
  installed: LocalInstall | null;
  installState: InstallState | null;
  onClose: () => void;
  onRetry: () => void;
  onInstall: (quantization: LocalQuantization) => void;
  onCancel: () => void;
}) {
  const model = detail?.model ?? null;
  const [quantization, setQuantization] = useState<string>('');
  const preferred = model ? bestQuantization(model, Boolean(capabilities?.webgpuAvailable)) : null;
  const chosen =
    model?.quantizations.find((item) => item.name === quantization) ?? preferred ?? model?.quantizations[0];

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const fit = useMemo<ModelFit | null>(
    () =>
      model && chosen && capabilities
        ? assessModelFit(chosen.download_bytes, capabilities)
        : null,
    [model, chosen, capabilities],
  );
  const installing = installState?.repo === model?.id;
  const canInstall = Boolean(
    model?.installable && chosen?.runtime_dtype && fit?.installable && !installed && !installing,
  );

  return (
    <>
      <div className="overlay hub-overlay" onClick={onClose} aria-hidden="true" />
      <aside
        className="hub-detail"
        role="dialog"
        aria-modal="true"
        aria-label={model ? `${model.id} local model details` : 'Local model details'}
      >
        <div className="hub-detail-head">
          <div className="min-w-0">
            <p className="eyebrow">Local model</p>
            <h2 className="truncate">{model ? model.id : 'Loading model…'}</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close local model detail">
            <X size={16} />
          </button>
        </div>

        {loading ? (
          <div className="mt-6 space-y-3" aria-live="polite">
            <p className="text-xs text-[var(--faint)]">Checking the pinned repository files…</p>
            <div className="hub-skeleton-line w-full" />
            <div className="hub-skeleton-line w-4/5" />
            <div className="hub-skeleton-line w-2/3" />
          </div>
        ) : null}

        {error ? (
          <div className="hub-error mt-6" role="alert">
            <p>{error}</p>
            <button type="button" className="btn-ghost !py-1.5 !text-[0.7rem]" onClick={onRetry}>
              <RefreshCw size={13} /> Try again
            </button>
          </div>
        ) : null}

        {model && !loading && !error ? (
          <div className="hub-detail-body">
            <div className="flex flex-wrap items-center gap-2">
              <span className="hub-badge" data-tone={localCompatibilityTone(model.compatibility)}>
                {localCompatibilityLabel(model.compatibility)}
              </span>
              {model.installable ? <span className="hub-pill"><Check size={11} /> Installable</span> : null}
              {installed ? <span className="hub-pill">Installed</span> : null}
            </div>

            <div className="mt-3 flex flex-wrap gap-2">
              <a
                href={model.repository_url}
                target="_blank"
                rel="noreferrer noopener"
                className="btn-ghost !py-1.5 !text-[0.7rem]"
              >
                <ExternalLink size={13} /> Hugging Face
              </a>
              <span className="btn-ghost !py-1.5 !text-[0.7rem] !cursor-default">
                <HardDrive size={13} /> {formatBytes(chosen?.download_bytes ?? model.download_bytes)}
              </span>
            </div>

            <div className="hub-activation" data-mode={model.installable ? 'hosted' : 'unsupported'}>
              <strong>
                {installed
                  ? 'Installed and pinned in this browser'
                  : model.installable
                    ? 'Verified for browser installation'
                    : 'Not offered for installation'}
              </strong>
              <p>{model.reasons[0] ?? 'Repository metadata is incomplete.'}</p>
              {model.reasons.length > 1 ? (
                <p className="hub-activation-reason">{model.reasons.slice(1).join(' ')}</p>
              ) : null}
              {model.warnings.map((warning) => (
                <p className="hub-activation-reason" key={warning}>{warning}</p>
              ))}
            </div>

            <dl className="hub-facts">
              <Fact label="Publisher" value={model.author} />
              <Fact label="Architecture" value={model.architecture ?? model.model_type} />
              <Fact label="Context" value={model.context_length ? formatCount(model.context_length) : null} />
              <Fact label="Licence" value={model.licence ?? 'Unknown'} />
              <Fact label="Downloads" value={formatCount(model.downloads)} />
              <Fact label="Updated" value={formatDate(model.last_modified)} />
              <Fact label="Runtime" value="Transformers.js · ONNX Runtime Web" />
            </dl>

            <section className="hub-detail-section" aria-labelledby="local-revision-title">
              <h3 id="local-revision-title">Pinned revision</h3>
              <p className="local-sha">{model.revision ?? 'No immutable SHA; installation is blocked.'}</p>
              <p className="hub-muted">
                The install worker fetches only this commit. Main-branch files are never executed or
                treated as pinned.
              </p>
            </section>

            <section className="hub-detail-section" aria-labelledby="local-runtime-title">
              <h3 id="local-runtime-title">Runtime and device fit</h3>
              <ul className="hub-readiness">
                <li className="hub-ready-row" data-state={capabilities?.webgpuAvailable ? 'true' : 'unknown'}>
                  <span className="hub-ready-icon">{capabilities?.webgpuAvailable ? <Check size={12} /> : <X size={12} />}</span>
                  <span>WebGPU adapter</span>
                  <span className="hub-ready-state">
                    {capabilities?.webgpuAvailable ? 'Available' : 'WASM fallback'}
                  </span>
                </li>
                <li className="hub-ready-row" data-state={fit?.installable ? 'true' : 'false'}>
                  <span className="hub-ready-icon">{fit?.installable ? <Check size={12} /> : <X size={12} />}</span>
                  <span>Estimated memory fit</span>
                  <span className="hub-ready-state">
                    {fit ? `${formatBytes(fit.requiredMemoryBytes)} needed` : 'Assessing'}
                  </span>
                  <span className="hub-ready-note">
                    {fit?.reasons[0] ?? 'The browser has not reported its limits.'}
                  </span>
                </li>
              </ul>
              <p className="hub-muted">
                Estimates include weights, runtime overhead and a reserve. They are approximate.
              </p>
            </section>

            {model.quantizations.length ? (
              <section className="hub-detail-section" aria-labelledby="local-quant-title">
                <h3 id="local-quant-title">ONNX artifacts</h3>
                <div className="local-quant-list">
                  {model.quantizations.map((item) => (
                    <label className="local-quant" data-active={chosen?.name === item.name} key={item.name}>
                      <input
                        type="radio"
                        name="local-quantization"
                        value={item.name}
                        checked={chosen?.name === item.name}
                        onChange={() => setQuantization(item.name)}
                        disabled={
                          Boolean(installed) ||
                          installing ||
                          !capabilities ||
                          !runtimeSupportsQuantization(item.name, capabilities.webgpuAvailable)
                        }
                      />
                      <span>
                        <strong>{item.name.toUpperCase()}</strong>
                        <small>{item.file}</small>
                      </span>
                      <span>{formatBytes(item.download_bytes)}</span>
                      {capabilities && !runtimeSupportsQuantization(item.name, capabilities.webgpuAvailable) ? (
                        <small className="local-quant-blocked">Needs WebGPU</small>
                      ) : null}
                    </label>
                  ))}
                </div>
                {!model.quantizations.some((item) => item.runtime_dtype) ? (
                  <p className="hub-muted">No artifact has a confirmed runtime dtype.</p>
                ) : null}
              </section>
            ) : null}

            <section className="hub-detail-section" aria-labelledby="local-files-title">
              <h3 id="local-files-title">Required files</h3>
              {model.required_files.length ? (
                <ul className="hub-file-list">
                  {model.required_files.map((file) => (
                    <li key={file.path}>
                      {file.path} <span className="hub-muted">· {formatBytes(file.size_bytes)}</span>
                    </li>
                  ))}
                  {chosen ? <li>{chosen.file} <span className="hub-muted">· {formatBytes(chosen.size_bytes)}</span></li> : null}
                </ul>
              ) : (
                <p className="hub-muted">The required files could not be confirmed.</p>
              )}
              <p className="hub-muted">
                Custom repository code is never executed. Repositories that need it are excluded.
              </p>
            </section>

            <section className="local-install-box" aria-labelledby="local-install-title">
              <h3 id="local-install-title">
                {installed ? 'Installed locally' : 'Download and install'}
              </h3>
              {installed ? (
                <p>
                  {installed.quantization.toUpperCase()} · {formatRevision(installed.revision)} ·{' '}
                  {formatBytes(installed.downloadBytes)}. Select this model in the composer to use it.
                </p>
              ) : (
                <>
                  <p>
                    Emberline will download only the selected artifact from the pinned commit. Nothing is
                    downloaded during discovery. Cancelling removes the partial cache for this model.
                  </p>
                  <p className="local-install-size">
                    {chosen ? `${chosen.name.toUpperCase()} · ${formatBytes(chosen.download_bytes)}` : 'Choose an artifact'}
                  </p>
                </>
              )}

              {installing && installState ? (
                <div className="local-progress" role="status" aria-live="polite">
                  <div className="local-progress-head">
                    <span>
                      {installState.phase === 'verifying'
                        ? 'Checking the pinned revision…'
                        : installState.phase === 'checking'
                          ? 'Verifying the revision after download…'
                          : `Downloading${installState.file ? ` ${installState.file}` : ' model files'}…`}
                    </span>
                    <span>{Math.round(installState.progress * 100)}%</span>
                  </div>
                  <div className="local-progress-track">
                    <div style={{ width: `${Math.round(installState.progress * 100)}%` }} />
                  </div>
                  <button type="button" className="btn-ghost !mt-3 !py-1.5 !text-[0.7rem]" onClick={onCancel}>
                    <X size={12} /> Cancel download
                  </button>
                </div>
              ) : installed ? null : (
                <button
                  type="button"
                  className="btn-primary !mt-3 !py-2 !px-4 !text-[0.72rem]"
                  disabled={!canInstall}
                  onClick={() => chosen && onInstall(chosen)}
                >
                  <Download size={14} />
                  {fit?.verdict === 'insufficient' ? 'Not suitable for this device' : model.installable ? 'Install this model' : 'Installation not offered'}
                </button>
              )}

              {installState?.repo === model.id && installState.error ? (
                <p className="local-install-error" role="alert">
                  <AlertTriangle size={13} /> {installState.error}
                </p>
              ) : null}
            </section>

            <p className="hub-disclaimer">
              The browser or operating system may evict cached weights. Installed metadata stays here, but
              a model may need to download again. No hardware information is sent to the backend.
            </p>
          </div>
        ) : null}
      </aside>
    </>
  );
}

export function LocalModels() {
  const [tab, setTab] = useState<Tab>('discover');
  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [items, setItems] = useState<LocalCatalogueModel[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cached, setCached] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [capabilities, setCapabilities] = useState<DeviceCapabilities | null>(null);
  const [installs, setInstalls] = useState<LocalInstall[]>([]);
  const [installsReady, setInstallsReady] = useState(false);

  const [detailId, setDetailId] = useState<string | null>(null);
  const [detail, setDetail] = useState<LocalModelDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailRetry, setDetailRetry] = useState(0);
  const [installState, setInstallState] = useState<InstallState | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const [artifacts, setArtifacts] = useState<CachedArtifact[]>([]);
  const [cacheScanning, setCacheScanning] = useState(false);
  const [updates, setUpdates] = useState<Record<string, UpdateInfo>>({});
  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void detectDeviceCapabilities().then((next) => {
      if (active) setCapabilities(next);
    });
    void Promise.resolve().then(() => {
      if (!active) return;
      setInstalls(loadInstalls());
      setInstallsReady(true);
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(query.trim()), 350);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (!active) return;
      setLoading(true);
      setError(null);
    });
    const sizeRange = LOCAL_SIZE_RANGES.find((range) => range.value === filters.size);
    api
      .localModels({
        q: debounced || undefined,
        architecture: filters.architecture || undefined,
        quantization: filters.quantization || undefined,
        compatibility: filters.compatibility || undefined,
        maxSizeMb: sizeRange?.megabytes,
        sort: filters.sort,
        limit: 12,
      })
      .then((data) => {
        if (!active) return;
        setItems(data.items);
        setCached(data.cached);
      })
      .catch((caught: unknown) => {
        if (!active) return;
        setItems([]);
        setError((caught as Error).message || 'The local model search failed.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    debounced,
    filters.architecture,
    filters.quantization,
    filters.compatibility,
    filters.size,
    filters.sort,
    reloadKey,
  ]);

  useEffect(() => {
    if (!detailId) return;
    let active = true;
    void Promise.resolve().then(() => {
      if (!active) return;
      setDetail(null);
      setDetailLoading(true);
      setDetailError(null);
    });
    api
      .localModel(detailId)
      .then((data) => {
        if (active) setDetail(data);
      })
      .catch((caught: unknown) => {
        if (active) setDetailError((caught as Error).message || 'Could not read this repository.');
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [detailId, detailRetry]);

  const scanCache = useCallback(async () => {
    setCacheScanning(true);
    try {
      setArtifacts(await cachedArtifacts());
    } finally {
      setCacheScanning(false);
    }
  }, []);

  useEffect(() => {
    if (tab !== 'installed' || !installsReady) return;
    void Promise.resolve().then(scanCache);
  }, [tab, installsReady, installs, scanCache]);

  const fitMap = useMemo(() => {
    const map = new Map<string, ModelFit>();
    if (!capabilities) return map;
    for (const item of items) {
      const choice = bestQuantization(item, capabilities.webgpuAvailable);
      map.set(item.id, assessModelFit(choice?.download_bytes ?? item.download_bytes, capabilities));
    }
    return map;
  }, [items, capabilities]);

  const visibleItems = useMemo(() => {
    if (filters.fit === '') return items;
    return items.filter((item) => {
      const fit = fitMap.get(item.id);
      return filters.fit === 'fits' ? fit?.installable : fit?.verdict === 'insufficient';
    });
  }, [items, filters.fit, fitMap]);

  const installedFor = useCallback(
    (id: string) => installs.find((item) => item.id === `local:${id}`) ?? null,
    [installs],
  );

  const changeFilter = (key: keyof Filters, value: string) => {
    setFilters((current) => ({ ...current, [key]: value }));
  };

  const startInstall = async (quantization: LocalQuantization) => {
    if (!detail || !capabilities) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setInstallState({
      repo: detail.model.id,
      phase: 'verifying',
      progress: 0,
      file: null,
      error: null,
    });
    try {
      planInstall(detail.model, capabilities, quantization, installs);
      const record = await installLocalModel(detail.model, quantization, capabilities, {
        signal: controller.signal,
        onPhase: (phase) =>
          setInstallState((current) =>
            current?.repo === detail.model.id ? { ...current, phase } : current,
          ),
        onProgress: (progress) =>
          setInstallState((current) =>
            current?.repo === detail.model.id
              ? {
                  ...current,
                  progress: Math.max(current.progress, progress.progress),
                  file: progress.file ?? current.file,
                }
              : current,
          ),
      });
      const next = upsertInstall(loadInstalls(), record);
      saveInstalls(next);
      setInstalls(next);
      setInstallState(null);
      setNotice(`${record.displayName} installed. It is now available in the composer.`);
      setDetailRetry((value) => value + 1);
    } catch (caught) {
      const message = (caught as Error).message || 'The model could not be installed.';
      setInstallState((current) =>
        current?.repo === detail.model.id
          ? { ...current, phase: 'downloading', error: message }
          : current,
      );
    } finally {
      abortRef.current = null;
    }
  };

  const cancelInstall = () => {
    abortRef.current?.abort();
    setInstallState((current) => (current ? { ...current, error: 'Download cancelled.' } : current));
  };

  const removeOne = async (install: LocalInstall) => {
    if (!window.confirm(`Remove ${install.displayName} and its cached files from this browser?`)) return;
    disposeLocalModelClient();
    const removed = await removeModelCache(install.repo);
    const next = removeInstall(loadInstalls(), install.id);
    saveInstalls(next);
    setInstalls(next);
    setNotice(`${install.displayName} removed${removed ? ` (${removed} cache entries)` : ''}.`);
    setUpdates((current) => {
      const copy = { ...current };
      delete copy[install.id];
      return copy;
    });
  };

  const removeAllManaged = async () => {
    if (!installs.length) return;
    if (!window.confirm('Remove every non-Qwen browser-local model and its cached files? This cannot be undone.')) return;
    disposeLocalModelClient();
    const removed = await clearManagedModelCache(installs.map((item) => item.repo));
    saveInstalls([]);
    setInstalls([]);
    setUpdates({});
    setNotice(`All managed local models removed${removed ? ` (${removed} cache entries)` : ''}.`);
  };

  const checkUpdates = async () => {
    setCheckingUpdates(true);
    const next: Record<string, UpdateInfo> = {};
    await Promise.all(
      installs.map(async (install) => {
        try {
          const fresh = await api.localModel(install.repo);
          next[install.id] = {
            current: fresh.model.revision,
            available: Boolean(fresh.model.revision && fresh.model.revision !== install.revision),
            error: null,
          };
        } catch (caught) {
          next[install.id] = { current: null, available: false, error: (caught as Error).message };
        }
      }),
    );
    setUpdates(next);
    setCheckingUpdates(false);
  };

  const cachedFor = (repo: string) => artifacts.filter((item) => item.repo === repo);
  const unregistered = unregisteredArtifacts(artifacts, installs);
  const totalCached = artifacts.reduce((sum, item) => sum + (item.bytes ?? 0), 0);
  const storage = capabilities?.storage ?? null;

  return (
    <div className="min-h-[100dvh]">
      <header className="app-topbar sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-[var(--hairline-soft)] px-4 py-3 backdrop-blur-md md:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <Link href="/models" className="icon-btn" aria-label="Back to Model Hub">
            <ArrowLeft size={15} />
          </Link>
          <BrandMark size={24} />
          <span className="font-display text-sm uppercase tracking-[0.2em]">{brand.name}</span>
          <span className="hidden text-[0.65rem] uppercase tracking-[0.16em] text-[var(--faint)] sm:inline">
            Local Models
          </span>
        </div>
        <nav className="flex items-center gap-1 text-xs text-[var(--muted)]">
          <Link href="/models" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem]">
            Model Hub
          </Link>
          <Link href="/chat" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem] max-[460px]:!hidden">
            Workspace
          </Link>
          <Link href="/settings" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem]">
            Settings
          </Link>
        </nav>
      </header>

      <main className="hub-page local-page">
        <section className="hub-hero local-hero" aria-labelledby="local-title">
          <p className="eyebrow">On-device · ONNX Runtime Web</p>
          <h1 id="local-title" className="display hub-title">
            Models that run
            <br />
            <em>in this browser.</em>
          </h1>
          <p className="hub-hero-copy">
            Find text-generation models with verified ONNX files, pin one immutable revision and install
            it only when you choose. Downloads are explicit. Nothing is sent to a cloud provider when a
            local model answers.
          </p>

          <div className="local-tabs" role="tablist" aria-label="Local model views">
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'discover'}
              className="chip"
              data-active={tab === 'discover'}
              onClick={() => setTab('discover')}
            >
              Discover
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'installed'}
              className="chip"
              data-active={tab === 'installed'}
              onClick={() => setTab('installed')}
            >
              Installed ({installs.length})
            </button>
          </div>
        </section>

        <HardwarePanel capabilities={capabilities} />

        {tab === 'discover' ? (
          <>
            <section className="hub-results local-search" aria-labelledby="local-search-title">
              <div className="hub-results-head">
                <div>
                  <h2 id="local-search-title">Compatible ONNX models</h2>
                  <p>Only verified-compatible models are offered for installation.</p>
                </div>
                <span className="hub-count">
                  {loading ? 'Checking repositories…' : `${visibleItems.length} on this page`}
                  {cached && !loading ? ' · cached' : ''}
                </span>
              </div>

              <form
                className="hub-search"
                role="search"
                onSubmit={(event) => {
                  event.preventDefault();
                  setDebounced(query.trim());
                }}
              >
                <Search size={18} className="hub-search-icon" aria-hidden="true" />
                <label htmlFor="local-search-input" className="sr-only">
                  Search compatible local models
                </label>
                <input
                  id="local-search-input"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Search by model name, author or keyword"
                  autoComplete="off"
                />
                {query ? (
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => {
                      setQuery('');
                      setDebounced('');
                    }}
                    aria-label="Clear search"
                  >
                    <X size={14} />
                  </button>
                ) : null}
              </form>

              <div className="hub-filters">
                <FilterSelect
                  label="Architecture"
                  value={filters.architecture}
                  onChange={(value) => changeFilter('architecture', value)}
                  placeholder="Any architecture"
                  options={LOCAL_ARCHITECTURES.filter((item) => item.value)}
                />
                <FilterSelect
                  label="Quantization"
                  value={filters.quantization}
                  onChange={(value) => changeFilter('quantization', value)}
                  placeholder="Any quantization"
                  options={LOCAL_QUANTIZATIONS.filter((item) => item.value)}
                />
                <FilterSelect
                  label="Download size"
                  value={filters.size}
                  onChange={(value) => changeFilter('size', value)}
                  placeholder="Any size"
                  options={LOCAL_SIZE_RANGES.filter((item) => item.value).map((item) => ({
                    value: item.value,
                    label: item.label,
                  }))}
                />
                <FilterSelect
                  label="Compatibility"
                  value={filters.compatibility}
                  onChange={(value) => changeFilter('compatibility', value)}
                  placeholder="Any state"
                  options={LOCAL_COMPATIBILITY}
                />
                <FilterSelect
                  label="Device fit"
                  value={filters.fit}
                  onChange={(value) => changeFilter('fit', value)}
                  placeholder="Any fit"
                  options={[
                    { value: 'fits', label: 'Fits this device' },
                    { value: 'insufficient', label: 'Exceeds this device' },
                  ]}
                />
                <label className="hub-filter">
                  <span>Sort</span>
                  <select
                    className="input"
                    value={filters.sort}
                    onChange={(event) => changeFilter('sort', event.target.value)}
                  >
                    {LOCAL_SORTS.map((item) => (
                      <option key={item.value} value={item.value}>{item.label}</option>
                    ))}
                  </select>
                </label>
              </div>

              <p className="hub-hint">
                Metadata checks are not an inference test. A model is installable only with a full commit
                SHA, readable config, tokenizer and recognised ONNX quantization.
              </p>

              {error ? (
                <div className="hub-error" role="alert">
                  <p>{error}</p>
                  <button
                    type="button"
                    className="btn-ghost !py-1.5 !text-[0.7rem]"
                    onClick={() => setReloadKey((value) => value + 1)}
                  >
                    <RefreshCw size={13} /> Try again
                  </button>
                </div>
              ) : loading ? (
                <div className="hub-grid" aria-live="polite" aria-busy="true">
                  {Array.from({ length: 6 }, (_, index) => <LocalModelCardSkeleton key={index} />)}
                </div>
              ) : visibleItems.length ? (
                <div className="hub-grid">
                  {visibleItems.map((model) => (
                    <LocalModelCard
                      key={model.id}
                      model={model}
                      fit={fitMap.get(model.id) ?? null}
                      installed={Boolean(installedFor(model.id))}
                      onOpen={() => setDetailId(model.id)}
                    />
                  ))}
                </div>
              ) : (
                <div className="hub-empty">
                  <HardDrive size={22} />
                  <h3>No compatible models found</h3>
                  <p>Try a shorter search, a wider size range or another architecture.</p>
                </div>
              )}
            </section>
          </>
        ) : (
          <section className="local-installed" aria-labelledby="installed-title">
            <div className="hub-results-head">
              <div>
                <h2 id="installed-title">Installed models</h2>
                <p>Metadata stays in this browser. Cached weights live in the browser Cache API.</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className="btn-ghost !py-1.5 !text-[0.68rem]"
                  onClick={() => void scanCache()}
                  disabled={cacheScanning}
                >
                  <RefreshCw size={12} className={cacheScanning ? 'animate-spin' : ''} /> Scan cache
                </button>
                <button
                  type="button"
                  className="btn-ghost !py-1.5 !text-[0.68rem]"
                  onClick={() => void checkUpdates()}
                  disabled={checkingUpdates || !installs.length}
                >
                  <RefreshCw size={12} className={checkingUpdates ? 'animate-spin' : ''} /> Check updates
                </button>
              </div>
            </div>

            <div className="local-storage-grid">
              <div>
                <span>Installed metadata</span>
                <strong>{installs.length} model{installs.length === 1 ? '' : 's'}</strong>
              </div>
              <div>
                <span>Reported download total</span>
                <strong>{formatBytes(installedBytes(installs))}</strong>
              </div>
              <div>
                <span>Measured cache</span>
                <strong>{formatBytes(totalCached)}</strong>
              </div>
              <div>
                <span>Browser quota available</span>
                <strong>{storage ? formatBytes(storage.availableBytes) : 'Not exposed'}</strong>
              </div>
            </div>

            {notice ? (
              <p className="local-notice" role="status">
                <Check size={13} /> {notice}
              </p>
            ) : null}

            {unregistered.length ? (
              <div className="local-warning">
                <AlertTriangle size={15} />
                <div>
                  <strong>{unregistered.length} cached artifact set is not registered</strong>
                  <p>
                    These files are in the Transformers.js cache but no install record owns them. They
                    may be from an older download or another tab. Emberline does not delete them
                    automatically.
                  </p>
                </div>
              </div>
            ) : null}

            {installs.length ? (
              <div className="local-install-list">
                {installs.map((install) => {
                  const cachedFiles = cachedFor(install.repo);
                  const update = updates[install.id];
                  return (
                    <article className="local-install-row" key={install.id}>
                      <div className="local-install-main">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3>{install.displayName}</h3>
                          <span className="hub-pill">{install.quantization.toUpperCase()}</span>
                          <span className="hub-pill">ONNX</span>
                          {update?.available ? (
                            <span className="hub-badge" data-tone="gated">Update available</span>
                          ) : null}
                        </div>
                        <p>{install.repo}</p>
                        <dl className="local-install-facts">
                          <div><dt>Revision</dt><dd>{formatRevision(install.revision)}</dd></div>
                          <div><dt>Size</dt><dd>{formatBytes(install.downloadBytes)}</dd></div>
                          <div><dt>Last used</dt><dd>{new Date(install.lastUsedAt).toLocaleDateString()}</dd></div>
                          <div><dt>Runtime</dt><dd>{install.lastDevice ? install.lastDevice.toUpperCase() : 'Not run yet'}</dd></div>
                          <div><dt>Cache files</dt><dd>{cachedFiles.length}{cachedFiles.length ? ` · ${formatBytes(cachedFiles.reduce((sum, item) => sum + (item.bytes ?? 0), 0))}` : ''}</dd></div>
                        </dl>
                        {update?.available ? (
                          <p className="local-update">
                            This repository has a newer revision ({formatRevision(update.current)}). The
                            installed copy stays pinned until you remove it and install the new revision.
                          </p>
                        ) : null}
                        {update?.error ? (
                          <p className="local-install-error">Update check failed: {update.error}</p>
                        ) : null}
                      </div>
                      <div className="local-install-actions">
                        <button
                          type="button"
                          className="btn-ghost !py-1.5 !text-[0.68rem]"
                          onClick={() => setDetailId(install.repo)}
                        >
                          Details
                        </button>
                        <button
                          type="button"
                          className="btn-ghost !py-1.5 !text-[0.68rem] !text-[#f0b4a6]"
                          onClick={() => void removeOne(install)}
                        >
                          <Trash2 size={12} /> Remove
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="hub-empty">
                <Download size={22} />
                <h3>No local models installed</h3>
                <p>Review a verified model, then download it here. The existing local Qwen model is unchanged.</p>
                <button type="button" className="btn-ghost !py-2 !text-[0.72rem]" onClick={() => setTab('discover')}>
                  Browse models
                </button>
              </div>
            )}

            <div className="local-danger">
              <div>
                <strong>Clear managed model cache</strong>
                <p>
                  Remove every model installed here and its cached files. The built-in Qwen cache and
                  other application storage are not touched.
                </p>
              </div>
              <button
                type="button"
                className="btn-ghost !py-1.5 !text-[0.68rem]"
                onClick={() => void removeAllManaged()}
                disabled={!installs.length}
              >
                <Trash2 size={12} /> Remove all
              </button>
            </div>

            <p className="hub-disclaimer">
              Browser storage is not permanent. The browser or operating system may evict cached weights
              under storage pressure or privacy settings. A pinned install record never changes by itself.
            </p>
          </section>
        )}
      </main>

      {detailId ? (
        <LocalModelDetailPanel
          detail={detail}
          loading={detailLoading}
          error={detailError}
          capabilities={capabilities}
          installed={installedFor(detailId)}
          installState={installState}
          onClose={() => {
            setDetailId(null);
            setDetail(null);
          }}
          onRetry={() => setDetailRetry((value) => value + 1)}
          onInstall={(quantization) => void startInstall(quantization)}
          onCancel={cancelInstall}
        />
      ) : null}
    </div>
  );
}
