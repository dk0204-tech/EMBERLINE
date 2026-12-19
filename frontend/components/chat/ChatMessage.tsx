'use client';

import { useState } from 'react';
import { Check, Copy, ExternalLink, Globe, Pencil, RefreshCw, Volume2, VolumeX, X } from 'lucide-react';
import Link from 'next/link';
import { Markdown } from '@/components/shared/Markdown';
import { ProcessingOrb } from './ProcessingOrb';
import type { ChatMessage as ChatMessageType } from '@/lib/types';
import { displayModelName } from '@/lib/model-identity';
import { formatWebDate, researchStageLabel, webSearchStatusLabel } from '@/lib/web-search';

function sourceDomain(source: { domain?: string; url: string }): string {
  if (source.domain) return source.domain;
  try {
    return new URL(source.url).hostname.replace(/^www\./, '');
  } catch {
    return source.url;
  }
}

export function ChatMessage({
  message,
  isStreaming,
  canRegenerate,
  onEdit,
  onRegenerate,
  canSpeak,
  isSpeaking,
  onSpeak,
}: {
  message: ChatMessageType;
  isStreaming: boolean;
  canRegenerate: boolean;
  onEdit: (id: string, content: string) => void;
  onRegenerate: () => void;
  canSpeak?: boolean;
  isSpeaking?: boolean;
  onSpeak?: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.content);
  const isUser = message.role === 'user';
  const empty = !message.content.trim();
  const usedWebSources = (message.webSources ?? []).filter((source) => source.used !== false);
  const excludedWebSources = (message.webSources ?? []).filter((source) => source.used === false);
  const webStatusNote =
    message.webSearch?.status &&
    !['ok', 'off', 'pending', 'not_needed'].includes(message.webSearch.status)
      ? webSearchStatusLabel(message.webSearch.status)
      : '';
  const sources = message.sources ?? [];
  const sourceCount = sources.length;
  const citedMarkers = Array.from(message.content.matchAll(/\[S(\d+)\]/g)).map((match) =>
    Number(match[1]),
  );
  const unknownCitations = Array.from(
    new Set(citedMarkers.filter((index) => index < 1 || index > sourceCount)),
  );
  const metadata = message.retrievalMetadata || {};

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard can be blocked */
    }
  };

  return (
    <article className="msg" aria-label={isUser ? 'Your message' : 'Assistant message'}>
      <div className={`avatar ${isUser ? 'user' : 'assistant'}`} aria-hidden="true">
        {isUser ? 'You' : 'EL'}
      </div>
      <div className="min-w-0">
        <div className="msg-head">
          <span>{isUser ? 'You' : 'Emberline'}</span>
          {message.provider === 'browser-local' ? (
            <span className="local-chip" title="Lightweight local model running in this browser">
              Local lightweight
            </span>
          ) : null}
          {message.incomplete ||
          message.completionStatus === 'completed_with_length' ||
          message.completionStatus === 'cancelled' ? (
            <span
              className="rounded-full border border-[rgba(232,128,106,0.45)] px-2 py-0.5 text-[0.6rem] text-[#f0b4a6]"
              title={message.finishReason ? `Provider finish reason: ${message.finishReason}` : undefined}
            >
              {message.completionStatus === 'cancelled' ? 'Stopped' : 'Incomplete'}
            </span>
          ) : null}
          {message.model ? (
            <span
              className="opacity-60"
              title={
                message.providerModel
                  ? `Actual provider: ${message.provider ?? 'unknown'} · provider model: ${message.providerModel}${message.durationMs !== undefined ? ` · ${message.durationMs} ms` : ''}`
                  : undefined
              }
            >
              · {message.provider ? `${message.provider} · ` : ''}
              {displayModelName(message.model)}
            </span>
          ) : null}
          <div className="msg-tools">
            {message.content ? (
              <button type="button" className="icon-btn" onClick={copy} aria-label="Copy message" title="Copy">
                {copied ? <Check size={13} /> : <Copy size={13} />}
              </button>
            ) : null}
            {isUser && !isStreaming ? (
              <button
                type="button"
                className="icon-btn"
                onClick={() => {
                  setDraft(message.content);
                  setEditing(true);
                }}
                aria-label="Edit message"
                title="Edit and resend"
              >
                <Pencil size={13} />
              </button>
            ) : null}
            {!isUser && canRegenerate && !isStreaming ? (
              <button type="button" className="icon-btn" onClick={onRegenerate} aria-label="Regenerate answer" title="Regenerate">
                <RefreshCw size={13} />
              </button>
            ) : null}
            {!isUser && canSpeak && message.content && !isStreaming ? (
              <button
                type="button"
                className="icon-btn"
                onClick={onSpeak}
                aria-label={isSpeaking ? 'Stop reading answer' : 'Read answer aloud'}
                title={isSpeaking ? 'Stop reading' : 'Read aloud'}
              >
                {isSpeaking ? <VolumeX size={13} /> : <Volume2 size={13} />}
              </button>
            ) : null}
          </div>
        </div>

        {message.images?.length ? (
          <div className="msg-images">
            {message.images.map((image, index) => (
              <img
                key={`${message.id}-${index}`}
                src={image.url || `data:${image.mime};base64,${image.data}`}
                alt={`Attached image ${index + 1}`}
              />
            ))}
          </div>
        ) : null}

        {editing ? (
          <div>
            <textarea
              className="msg-editor"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              aria-label="Edit your message"
              onKeyDown={(event) => {
                if (event.key === 'Escape') setEditing(false);
                if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                  onEdit(message.id, draft);
                  setEditing(false);
                }
              }}
            />
            <div className="mt-2 flex gap-2">
              <button
                type="button"
                className="send-btn"
                onClick={() => {
                  onEdit(message.id, draft);
                  setEditing(false);
                }}
              >
                Resend
              </button>
              <button type="button" className="icon-btn" onClick={() => setEditing(false)} aria-label="Cancel edit">
                <X size={14} />
              </button>
            </div>
          </div>
        ) : isUser ? (
          <p className="msg-user-text">{message.content}</p>
        ) : empty && isStreaming ? (
          <div className="flex items-center gap-2" role="status" aria-live="polite">
            <ProcessingOrb active />
            <span className="thinking">
              {message.researchStage && message.researchStage !== 'completed'
                ? `${researchStageLabel(message.researchStage)}…`
                : 'Processing'}
            </span>
          </div>
        ) : empty ? (
          <p className="text-sm text-[var(--faint)]">No content.</p>
        ) : (
          <div className={isStreaming ? 'markdown-stream' : ''}>
            <Markdown content={message.content} />
            {isStreaming ? <span className="cursor-blink inline-block" aria-hidden="true" /> : null}
          </div>
        )}

        {(message.incomplete || message.completionStatus === 'cancelled') && !isStreaming ? (
          <div
            className="mt-2 rounded-md border border-[rgba(232,128,106,0.35)] px-3 py-2 text-[0.7rem] text-[#f0b4a6]"
            role="status"
          >
            {message.completionStatus === 'cancelled'
              ? 'Generation was stopped by you. The partial answer may be incomplete.'
              : message.completionStatus === 'completed_with_length' || message.finishReason === 'length'
                ? 'This answer stopped at the model output limit and is incomplete. Choose Detailed length or ask for the remaining part.'
                : `This answer ended early and is incomplete${message.finishReason ? ` (${message.finishReason})` : ''}.`}
          </div>
        ) : null}

        {!isUser && isStreaming && !empty && message.researchStage && message.researchStage !== 'completed' && message.researchStage !== 'generating_answer' ? (
          <div
            className="mb-2 flex items-center gap-2 text-[0.7rem] text-[var(--muted)]"
            role="status"
            aria-live="polite"
          >
            <ProcessingOrb active />
            <span>{researchStageLabel(message.researchStage)}…</span>
          </div>
        ) : null}

        {sources.length > 0 && !isStreaming ? (
          <div className="msg-sources" aria-label="Document sources">
            <div className="msg-sources-head">
              <span>
                Sources ({sourceCount}) · {String(metadata.method || sources[0]?.retrieval || 'retrieval')}
              </span>
              {typeof metadata.documents_searched === 'number' ? (
                <span>
                  {String(metadata.documents_searched)} document(s) searched ·{' '}
                  {typeof metadata.selected_chunks === 'number'
                    ? `${String(metadata.selected_chunks)} passage(s) selected`
                    : `${sourceCount} cited`}
                  {typeof metadata.duration_ms === 'number' ? ` · ${String(metadata.duration_ms)} ms` : ''}
                  {metadata.fallback_reason ? ` · fallback: ${String(metadata.fallback_reason)}` : ''}
                </span>
              ) : null}
            </div>
            <ol className="msg-source-list">
              {sources.map((source, index) => (
                <li key={`${source.document_id}-${source.page}-${source.chunk_index ?? index}`} className="msg-source">
                  <div className="msg-source-title">
                    <span className="msg-source-index">S{index + 1}</span>
                    <Link
                      href={`/library?doc=${encodeURIComponent(source.document_id)}&page=${source.page}`}
                      className="ws-link"
                    >
                      {source.filename} · page {source.page}
                    </Link>
                    {typeof source.chunk_index === 'number' ? (
                      <span className="opacity-60">chunk {source.chunk_index}</span>
                    ) : null}
                    {source.retrieval ? (
                      <span className="opacity-60">method {source.retrieval}</span>
                    ) : null}
                    {typeof source.score === 'number' ? (
                      <span className="opacity-60">score {source.score.toFixed(3)}</span>
                    ) : null}
                    {source.collection ? (
                      <span className="opacity-60">collection {source.collection}</span>
                    ) : null}
                  </div>
                  {source.snippet ? <p className="msg-source-snippet">{source.snippet}</p> : null}
                </li>
              ))}
            </ol>
            {unknownCitations.length > 0 ? (
              <p className="mt-1.5 text-[0.62rem] leading-relaxed text-[#f0b4a6]" role="status">
                Ignored unknown citation marker(s):{' '}
                {unknownCitations.map((index) => `[S${index}]`).join(' ')}. Only retrieved sources can
                be cited.
              </p>
            ) : null}
            <p className="msg-source-note">
              Grounded passages from your own documents. Statements without a citation are model
              explanation or general knowledge.
            </p>
          </div>
        ) : null}

        {!isUser && (usedWebSources.length > 0 || excludedWebSources.length > 0 || webStatusNote) ? (
          <div className="mt-3" aria-label="Web sources">
            {usedWebSources.length > 0 ? (
              <>
                <div className="mb-1.5 text-[0.65rem] font-medium uppercase tracking-wide text-[var(--faint)]">
                  Web sources
                </div>
                <div className="grid gap-2">
                  {usedWebSources.map((source, index) => (
                    <a
                      key={source.id || source.url}
                      href={source.url}
                      target="_blank"
                      rel="noopener noreferrer nofollow"
                      className="block rounded-md border border-[var(--hairline-soft)] p-2 text-left transition-colors hover:border-[var(--hairline)]"
                    >
                      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[0.62rem] text-[var(--muted)]">
                        <Globe size={10} aria-hidden="true" />
                        <span>
                          [W{index + 1}] {sourceDomain(source)}
                        </span>
                        {source.published_date ? (
                          <span>· Published {formatWebDate(source.published_date)}</span>
                        ) : null}
                        {source.retrieved_at ? (
                          <span>· Retrieved {formatWebDate(source.retrieved_at)}</span>
                        ) : null}
                        {typeof source.relevance === 'number' ? (
                          <span>
                            · Relevance{' '}
                            {source.relevance <= 1
                              ? `${Math.round(source.relevance * 100)}%`
                              : source.relevance}
                          </span>
                        ) : null}
                      </div>
                      <div className="mt-0.5 flex items-start justify-between gap-2 text-[0.75rem] font-medium">
                        <span>{source.title}</span>
                        <ExternalLink size={11} className="mt-0.5 shrink-0 opacity-60" aria-hidden="true" />
                      </div>
                      {source.description ? (
                        <p className="mt-0.5 line-clamp-2 text-[0.66rem] leading-relaxed text-[var(--faint)]">
                          {source.description}
                        </p>
                      ) : null}
                      <div className="mt-0.5 truncate text-[0.58rem] text-[var(--faint)]">
                        {source.url}
                      </div>
                    </a>
                  ))}
                </div>
              </>
            ) : null}
            {excludedWebSources.length > 0 ? (
              <p className="mt-1.5 text-[0.62rem] leading-relaxed text-[var(--faint)]">
                Excluded from answer context:{' '}
                {excludedWebSources
                  .map((source) =>
                    `${source.title || sourceDomain(source)}${
                      source.excluded_reason ? ` (${source.excluded_reason})` : ''
                    }`,
                  )
                  .join(', ')}
              </p>
            ) : null}
            {webStatusNote ? (
              <p className="mt-1.5 text-[0.62rem] leading-relaxed text-[var(--faint)]" role="status">
                {webStatusNote}
              </p>
            ) : null}
          </div>
        ) : null}

        {message.error ? (
          <div className="error-box" role="alert">
            {message.error}
          </div>
        ) : null}
      </div>
    </article>
  );
}
