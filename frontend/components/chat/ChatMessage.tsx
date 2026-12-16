'use client';

import { useState } from 'react';
import { Check, Copy, FileText, Pencil, RefreshCw, Volume2, VolumeX, X } from 'lucide-react';
import { Markdown } from '@/components/shared/Markdown';
import { ProcessingOrb } from './ProcessingOrb';
import type { ChatMessage as ChatMessageType } from '@/lib/types';
import { displayModelName } from '@/lib/model-identity';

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
          <div className="flex items-center gap-2">
            <ProcessingOrb active />
            <span className="thinking">
              <span className="dot" />
              <span className="dot" />
              <span className="dot" />
              Processing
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

        {message.sources?.length && !isStreaming ? (
          <div className="mt-2 flex flex-wrap gap-1.5" aria-label="Document sources">
            {message.sources.map((source) => (
              <span
                key={`${source.document_id}-${source.page}`}
                className="inline-flex items-center gap-1 rounded-full border border-[var(--hairline-soft)] px-2 py-0.5 text-[0.6rem] text-[var(--faint)]"
              >
                <FileText size={10} />
                {source.filename} · p.{source.page}
              </span>
            ))}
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
