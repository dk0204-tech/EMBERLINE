'use client';

import { useEffect, useState } from 'react';
import {
  Bookmark,
  BookmarkCheck,
  Check,
  Copy,
  ExternalLink,
  Minus,
  RefreshCw,
  X,
} from 'lucide-react';
import { CompatibilityBadge } from './CompatibilityBadge';
import { LifecycleBadge } from './LifecycleBadge';
import {
  formatCount,
  formatDate,
  formatParameters,
  type HubDetailResponse,
  type ModelStatus,
} from '@/lib/hub';

function Fact({ label, value }: { label: string; value: string | null }) {
  if (!value) return null;
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function ReadinessRow({
  label,
  value,
  note,
}: {
  label: string;
  value: true | false | null;
  note?: string | null;
}) {
  return (
    <li className="hub-ready-row" data-state={value === null ? 'unknown' : String(value)}>
      <span className="hub-ready-icon" aria-hidden="true">
        {value === true ? <Check size={12} /> : value === false ? <X size={12} /> : <Minus size={12} />}
      </span>
      <span>{label}</span>
      <span className="hub-ready-state">
        {value === true ? 'Confirmed' : value === false ? 'Not confirmed' : 'Not checked'}
      </span>
      {note ? <span className="hub-ready-note">{note}</span> : null}
    </li>
  );
}

function Readiness({ status }: { status: ModelStatus }) {
  const { readiness, timestamps } = status;
  return (
    <section className="hub-detail-section" aria-labelledby="hub-readiness-title">
      <h3 id="hub-readiness-title">Execution readiness</h3>
      <ul className="hub-readiness">
        <ReadinessRow label="Hub discovery confirmed" value={readiness.discovery_confirmed} />
        <ReadinessRow
          label="Provider mapping confirmed"
          value={readiness.provider_mapping_confirmed}
          note={timestamps.provider_mapping_checked_at ? `Checked ${timestamps.provider_mapping_checked_at}` : null}
        />
        <ReadinessRow
          label="Hosted route connectivity confirmed"
          value={readiness.provider_connectivity_confirmed}
          note={
            timestamps.provider_connectivity_checked_at
              ? `Checked ${timestamps.provider_connectivity_checked_at}`
              : null
          }
        />
        <ReadinessRow
          label="Model ID confirmed"
          value={readiness.model_id_confirmed}
          note={timestamps.model_verified_at ? `Verified ${timestamps.model_verified_at}` : null}
        />
        <ReadinessRow
          label="Hosted execution configured"
          value={readiness.hosted_execution_configured}
        />
        <ReadinessRow
          label="Actual inference tested"
          value={readiness.inference_tested}
          note={
            timestamps.inference_verified_at
              ? `Verified ${timestamps.inference_verified_at}`
              : 'Only an explicit operator check can set this'
          }
        />
      </ul>
      {status.last_inference_attempt && !readiness.inference_tested ? (
        <p className="hub-attempt" role="status">
          Last inference attempt: {status.last_inference_attempt.status.replace(/_/g, ' ')} at{' '}
          {status.last_inference_attempt.checked_at}
          {status.last_inference_attempt.error_code
            ? ` (${status.last_inference_attempt.error_code})`
            : ''}
          . No prompt or response text is stored.
        </p>
      ) : null}
    </section>
  );
}

function ConfigurationBlock({
  configuration,
}: {
  configuration: NonNullable<HubDetailResponse['activation']['configuration']>;
}) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(configuration.env);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };
  return (
    <section className="hub-config" aria-labelledby="hub-config-title">
      <div className="hub-config-head">
        <h3 id="hub-config-title">Server configuration required</h3>
        <button type="button" className="btn-ghost !py-1.5 !px-2.5 !text-[0.62rem]" onClick={() => void copy()}>
          <Copy size={12} />
          {copied ? 'Copied' : 'Copy snippet'}
        </button>
      </div>
      <pre>{configuration.env}</pre>
      {configuration.optional_pinned_entry ? (
        <p>
          Optional provider pin: <code>{configuration.optional_pinned_entry}</code>
        </p>
      ) : null}
      <p>{configuration.note}</p>
      <p className="hub-config-warning">No token is included. Emberline does not change server configuration.</p>
    </section>
  );
}

export function ModelDetailPanel({
  detail,
  loading,
  error,
  saved,
  onSave,
  onRetry,
  onRefreshStatus,
  onClose,
}: {
  detail: HubDetailResponse | null;
  loading: boolean;
  error: string | null;
  saved: boolean;
  onSave: () => void;
  onRetry: () => void;
  onRefreshStatus?: () => void;
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const model = detail?.model;
  const parameters = formatParameters(model?.parameters);
  const architectures = Array.isArray(model?.config?.architectures)
    ? (model?.config?.architectures as unknown[]).filter((item): item is string => typeof item === 'string')
    : [];

  return (
    <>
      <div className="overlay hub-overlay" onClick={onClose} aria-hidden="true" />
      <aside
        className="hub-detail"
        role="dialog"
        aria-modal="true"
        aria-label={model ? `${model.id} details` : 'Model details'}
      >
        <div className="hub-detail-head">
          <div className="min-w-0">
            <p className="eyebrow">Model detail</p>
            <h2 className="truncate">{model ? model.id : 'Loading model…'}</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close model detail">
            <X size={16} />
          </button>
        </div>

        {loading ? (
          <div className="mt-6 space-y-3" aria-live="polite">
            <p className="text-xs text-[var(--faint)]">Reading metadata from the Hugging Face Hub…</p>
            <div className="hub-skeleton-line w-2/3 !h-5" />
            <div className="hub-skeleton-line w-full" />
            <div className="hub-skeleton-line w-11/12" />
            <div className="hub-skeleton-line w-4/5" />
          </div>
        ) : null}

        {error ? (
          <div className="hub-error mt-6" role="alert">
            <p>{error}</p>
            <button type="button" className="btn-ghost !py-1.5 !text-[0.7rem]" onClick={onRetry}>
              <RefreshCw size={13} />
              Try again
            </button>
          </div>
        ) : null}

        {model && !loading && !error ? (
          <div className="hub-detail-body">
            <div className="flex flex-wrap items-center gap-2">
              {detail?.status ? (
                <LifecycleBadge state={detail.status.state} label={detail.status.label} />
              ) : null}
              {detail?.status?.label.toUpperCase() === model.compatibility ? null : (
                <CompatibilityBadge label={model.compatibility} />
              )}
              {model.gated ? <span className="hub-badge" data-tone="gated">GATED</span> : null}
              {model.hosted_available ? (
                <span className="hub-pill">Hosted provider available</span>
              ) : (
                <span className="hub-pill">No hosted provider</span>
              )}
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button type="button" className="btn-ghost !py-1.5 !text-[0.7rem]" onClick={onSave}>
                {saved ? <BookmarkCheck size={13} /> : <Bookmark size={13} />}
                {saved ? 'Saved' : 'Save model'}
              </button>
              <a
                href={model.repository_url}
                target="_blank"
                rel="noreferrer noopener"
                className="btn-ghost !py-1.5 !text-[0.7rem]"
              >
                <ExternalLink size={13} />
                Hugging Face
              </a>
              {onRefreshStatus ? (
                <button
                  type="button"
                  className="btn-ghost !py-1.5 !text-[0.7rem]"
                  onClick={onRefreshStatus}
                  title="Reload the server model catalogue after a configuration change"
                >
                  <RefreshCw size={13} />
                  Reload server status
                </button>
              ) : null}
            </div>

            <p className="hub-description">
              {model.description ||
                'This repository has no readable model card summary. The metadata below is from the Hub.'}
            </p>

            <div className="hub-activation" data-mode={detail?.activation.mode}>
              <strong>
                {detail?.executable ? 'Executable on this server' : 'Not executable here'}
              </strong>
              <p>{detail?.activation.message}</p>
              {detail?.status?.reasons.length ? (
                <p className="hub-activation-reason">{detail.status.reasons.join(' ')}</p>
              ) : null}
            </div>

            {detail?.activation.configuration ? (
              <ConfigurationBlock configuration={detail.activation.configuration} />
            ) : null}

            {detail?.status ? <Readiness status={detail.status} /> : null}

            <dl className="hub-facts">
              <Fact label="Publisher" value={model.author} />
              <Fact label="Task" value={model.task ? model.task.replace(/-/g, ' ') : null} />
              <Fact label="Library" value={model.library} />
              <Fact label="Parameters" value={parameters} />
              <Fact label="Licence" value={model.licence ?? 'Unknown'} />
              <Fact label="Downloads" value={formatCount(model.downloads)} />
              <Fact label="Likes" value={formatCount(model.likes)} />
              <Fact label="Updated" value={formatDate(model.last_modified)} />
              <Fact label="Created" value={formatDate(model.created_at)} />
              <Fact label="Revision" value={model.revision ? model.revision.slice(0, 12) : null} />
            </dl>

            <section className="hub-detail-section" aria-labelledby="hub-providers-title">
              <h3 id="hub-providers-title">Inference providers</h3>
              {model.providers.length === 0 ? (
                <p className="hub-muted">No inference provider reports this repository.</p>
              ) : (
                <ul className="hub-provider-list">
                  {model.providers.map((provider) => (
                    <li key={provider.name} className="hub-provider">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className="hub-status-dot"
                          data-status={provider.status}
                          aria-hidden="true"
                        />
                        <strong>{provider.name}</strong>
                        <span className="hub-provider-status">{provider.status}</span>
                        {provider.is_free ? <span className="hub-pill">Free tier</span> : null}
                        {provider.supports_tools ? <span className="hub-pill">Tools</span> : null}
                      </div>
                      <p className="hub-provider-meta">
                        {provider.context_length
                          ? `${formatCount(provider.context_length)} context`
                          : 'Context length not reported'}
                        {provider.pricing
                          ? ` · input $${provider.pricing.input ?? '?'} / output $${provider.pricing.output ?? '?'} per 1M tokens`
                          : ' · Pricing not reported'}
                      </p>
                      {provider.supported_parameters.length ? (
                        <p className="hub-provider-params">
                          Parameters: {provider.supported_parameters.slice(0, 10).join(', ')}
                          {provider.supported_parameters.length > 10 ? '…' : ''}
                        </p>
                      ) : null}
                      {provider.provider_model_id ? (
                        <p className="hub-provider-params">
                          Provider model id: {provider.provider_model_id}
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {architectures.length ? (
              <section className="hub-detail-section" aria-labelledby="hub-arch-title">
                <h3 id="hub-arch-title">Architecture</h3>
                <p className="hub-muted">{architectures.join(', ')}</p>
              </section>
            ) : null}

            {model.files && model.files.length ? (
              <section className="hub-detail-section" aria-labelledby="hub-files-title">
                <h3 id="hub-files-title">Repository files</h3>
                <ul className="hub-file-list">
                  {model.files.slice(0, 18).map((file) => (
                    <li key={file}>{file}</li>
                  ))}
                </ul>
                {(model.file_count ?? 0) > 18 ? (
                  <p className="hub-muted">and {(model.file_count ?? 0) - 18} more files.</p>
                ) : null}
              </section>
            ) : null}

            <p className="hub-disclaimer">
              Metadata comes from the Hugging Face Hub. Metadata verification does not prove that
              inference works, and no weights are downloaded here.
            </p>
          </div>
        ) : null}
      </aside>
    </>
  );
}
