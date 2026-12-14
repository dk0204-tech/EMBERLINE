'use client';

import { Bookmark, BookmarkCheck, ExternalLink } from 'lucide-react';
import { CompatibilityBadge } from './CompatibilityBadge';
import { LifecycleBadge } from './LifecycleBadge';
import {
  formatCount,
  formatParameters,
  type HubCardItem,
} from '@/lib/hub';

export function ModelCard({
  model,
  saved,
  onSave,
  onOpen,
}: {
  model: HubCardItem;
  saved: boolean;
  onSave: () => void;
  onOpen: () => void;
}) {
  const name = model.id.split('/').slice(1).join('/') || model.id;
  const parameters = formatParameters(model.parameters);
  return (
    <article className="hub-card">
      <div className="hub-card-head">
        <span className="hub-card-author" title={model.author}>
          {model.author}
        </span>
        <button
          type="button"
          className="hub-save"
          data-saved={saved}
          aria-label={saved ? `Remove ${model.id} from saved models` : `Save ${model.id}`}
          aria-pressed={saved}
          onClick={onSave}
        >
          {saved ? <BookmarkCheck size={15} /> : <Bookmark size={15} />}
        </button>
      </div>

      <button type="button" className="hub-card-title" onClick={onOpen}>
        {name}
      </button>
      <p className="hub-card-id">{model.id}</p>

      <div className="hub-card-badges">
        {model.execution && model.execution.label.toUpperCase() === model.compatibility ? null : (
          <CompatibilityBadge label={model.compatibility} />
        )}
        {model.execution ? (
          <LifecycleBadge state={model.execution.state} label={model.execution.label} />
        ) : null}
        <span className="hub-task">{model.task ? model.task.replace(/-/g, ' ') : 'Task unknown'}</span>
      </div>

      <dl className="hub-stats">
        <div>
          <dt>Downloads</dt>
          <dd>{formatCount(model.downloads)}</dd>
        </div>
        <div>
          <dt>Likes</dt>
          <dd>{formatCount(model.likes)}</dd>
        </div>
        <div>
          <dt>Licence</dt>
          <dd>{model.licence ?? 'Unknown'}</dd>
        </div>
        {parameters ? (
          <div>
            <dt>Parameters</dt>
            <dd>{parameters}</dd>
          </div>
        ) : null}
      </dl>

      <div className="hub-card-foot">
        <span className="hub-hosted">
          {model.execution?.inference_verified
            ? 'Inference verified'
            : model.execution?.executable
              ? 'Selectable in chat'
              : model.hosted_available === true
            ? `Hosted · ${model.provider_count ?? 0} provider${model.provider_count === 1 ? '' : 's'}`
            : model.hosted_available === false
              ? 'No hosted provider'
              : 'Hosted state not stored'}
        </span>
        <span className="flex items-center gap-1">
          <button type="button" className="hub-details" onClick={onOpen}>
            Details
          </button>
          <a
            href={model.repository_url}
            target="_blank"
            rel="noreferrer noopener"
            className="hub-repo-link"
            aria-label={`Open ${model.id} on Hugging Face`}
          >
            <ExternalLink size={12} />
          </a>
        </span>
      </div>
    </article>
  );
}

export function ModelCardSkeleton() {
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
