'use client';

import { Database, Download, HardDrive } from 'lucide-react';
import { formatCount } from '@/lib/hub';
import {
  formatBytes,
  formatRevision,
  localCompatibilityLabel,
  localCompatibilityTone,
  type LocalCatalogueModel,
} from '@/lib/local-models';
import type { ModelFit } from '@/lib/local-inference/device';

export function LocalModelCard({
  model,
  fit,
  installed,
  onOpen,
}: {
  model: LocalCatalogueModel;
  fit: ModelFit | null;
  installed: boolean;
  onOpen: () => void;
}) {
  const chosen = model.quantizations[0];
  const size = fit?.downloadBytes || chosen?.download_bytes || model.download_bytes;
  return (
    <article className="hub-card local-card">
      <div className="hub-card-head">
        <span className="hub-card-author" title={model.author}>
          {model.author}
        </span>
        <span
          className="hub-badge"
          data-tone={localCompatibilityTone(model.compatibility)}
          title="Compatibility is based on verified repository metadata."
        >
          {localCompatibilityLabel(model.compatibility)}
        </span>
      </div>
      <button type="button" className="hub-card-title" onClick={onOpen}>
        {model.id.split('/').slice(1).join('/') || model.id}
      </button>
      <p className="hub-card-id">{model.id}</p>

      <div className="hub-card-badges">
        <span className="hub-task">{model.architecture ?? model.model_type ?? 'Architecture unknown'}</span>
        {chosen ? <span className="hub-pill">{chosen.name.toUpperCase()}</span> : null}
        {model.context_length ? (
          <span className="hub-pill">{formatCount(model.context_length)} ctx</span>
        ) : null}
      </div>

      <dl className="hub-stats">
        <div>
          <dt>Download</dt>
          <dd>{formatBytes(size)}</dd>
        </div>
        <div>
          <dt>Revision</dt>
          <dd>{formatRevision(model.revision) ?? 'Unpinned'}</dd>
        </div>
        <div>
          <dt>Downloads</dt>
          <dd>{formatCount(model.downloads)}</dd>
        </div>
        <div>
          <dt>Licence</dt>
          <dd>{model.licence ?? 'Unknown'}</dd>
        </div>
      </dl>

      <p className="local-fit-line" data-verdict={fit?.verdict ?? 'unknown'}>
        <HardDrive size={12} />
        {installed
          ? 'Installed in this browser'
          : fit
            ? fit.verdict === 'compatible'
              ? 'Fits this device'
              : fit.verdict === 'tight'
                ? 'Close to this device limit'
                : fit.verdict === 'insufficient'
                  ? 'Not suitable for this device'
                  : 'Resource fit not confirmed'
            : 'Checking device…'}
      </p>

      <div className="hub-card-foot">
        <span className="hub-hosted">
          <Database size={11} /> {model.quantizations.length} artifact{model.quantizations.length === 1 ? '' : 's'}
        </span>
        <button type="button" className="hub-details" onClick={onOpen}>
          {installed ? 'Manage' : 'Review'}
          {!installed && model.installable ? <Download size={11} /> : null}
        </button>
      </div>
    </article>
  );
}

export function LocalModelCardSkeleton() {
  return (
    <div className="hub-card hub-skeleton" aria-hidden="true">
      <div className="hub-skeleton-line w-1/3" />
      <div className="hub-skeleton-line mt-4 w-4/5 !h-5" />
      <div className="hub-skeleton-line mt-2 w-2/3" />
      <div className="hub-skeleton-line mt-4 w-1/2" />
      <div className="hub-skeleton-line mt-3 w-full !h-14" />
      <div className="hub-skeleton-line mt-4 w-2/3" />
    </div>
  );
}
