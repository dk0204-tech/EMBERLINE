'use client';

import { useRef, useState } from 'react';
import { Check, Copy, FileScan, Send, Sparkles, X } from 'lucide-react';
import { api } from '@/lib/api';
import type { DocumentIngestResult } from '@/lib/types';

type ReaderResult = DocumentIngestResult & { inline?: boolean };

export function DocumentPanel({
  open,
  onClose,
  onSend,
  onAttachDocument,
  ocrEnabled,
  maxMb,
  maxPages,
  token,
  persistenceEnabled,
}: {
  open: boolean;
  onClose: () => void;
  onSend: (text: string, documentIds: string[]) => void;
  onAttachDocument: (document: DocumentIngestResult) => void;
  ocrEnabled: boolean;
  maxMb: number;
  maxPages: number;
  token: string | null;
  persistenceEnabled: boolean;
}) {
  const [result, setResult] = useState<ReaderResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [filename, setFilename] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);

  if (!open) return null;

  const read = async (file: File | undefined) => {
    if (!file) return;
    setLoading(true);
    setError(null);
    setResult(null);
    setFilename(file.name);
    try {
      if (token && persistenceEnabled) {
        // One request validates, extracts, chunks and stores the document.
        const indexed = await api.ingestDocument(file, token);
        setResult(indexed);
        onAttachDocument(indexed);
      } else {
        const extracted = await api.ocr(file, token);
        setResult({
          id: 'inline',
          filename: extracted.filename,
          mime: extracted.mime,
          page_count: Math.max(1, extracted.pages.length),
          char_count: extracted.char_count,
          chunk_count: 0,
          created_at: new Date().toISOString(),
          engine: extracted.engine,
          truncated: extracted.truncated,
          duplicate: false,
          text: extracted.text,
          pages: extracted.pages,
          inline: true,
        });
      }
    } catch (readError) {
      setError((readError as Error).message);
    } finally {
      setLoading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const copy = async () => {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      /* ignore */
    }
  };

  const sendSummary = () => {
    if (!result) return;
    if (!result.inline) {
      onSend(
        'Summarize the attached document in clear sections. Name the main points, any numbers, and what remains uncertain. Cite the page for each section.',
        [result.id],
      );
      return;
    }
    onSend(
      `Summarize this document in clear sections. Name the main points, any numbers, and what remains uncertain.\n\n---\n${result.text}`,
      [],
    );
  };

  const sendQuestion = () => {
    if (!result) return;
    if (!result.inline) {
      onSend('Here is a document I attached. Help me understand its key ideas and structure.', [
        result.id,
      ]);
      return;
    }
    onSend(`Here is a document I extracted. Help me understand it.\n\n---\n${result.text}`, []);
  };

  return (
    <section className="document-panel" aria-label="Document reader">
      <div className="mx-auto max-w-[860px]">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <FileScan size={15} className="text-[var(--apricot)]" />
            <h2 className="text-xs uppercase tracking-[0.16em] text-[var(--muted)]">Document reader</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close document panel">
            <X size={14} />
          </button>
        </div>

        {!ocrEnabled ? (
          <p className="notice mt-3">
            OCR is not available on this server. The backend reports that Tesseract is not installed.
            PDFs with embedded text still work.
          </p>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            id="document-file"
            type="file"
            accept="image/png,image/jpeg,image/webp,application/pdf,text/plain,.docx"
            className="sr-only"
            onChange={(event) => void read(event.target.files?.[0])}
          />
          <button type="button" className="btn-ghost !py-2 !text-xs" onClick={() => fileRef.current?.click()}>
            Choose file
          </button>
          <span className="text-[0.68rem] text-[var(--faint)]">
            PNG · JPEG · WEBP · PDF · TXT · DOCX · up to {maxMb} MB · {maxPages} PDF pages
          </span>
          {filename ? <span className="text-[0.68rem] text-[var(--muted)]">· {filename}</span> : null}
          {loading ? <span className="spinner" aria-label="Reading document" /> : null}
        </div>

        {error ? (
          <div className="error-box mt-3" role="alert">
            {error}
          </div>
        ) : null}
        {result && !result.inline ? (
          <p className="mt-3 text-[0.68rem] text-[var(--muted)]">
            {result.duplicate ? 'Already indexed · reused' : 'Indexed for document Q&A'} ·{' '}
            {result.chunk_count} chunks · {result.page_count} page
            {result.page_count === 1 ? '' : 's'} · answers can cite pages.
          </p>
        ) : result?.inline ? (
          <p className="mt-3 text-[0.68rem] text-[var(--faint)]">
            Sent inline only: document indexing is unavailable without an account.
          </p>
        ) : null}

        {result ? (
          <div className="mt-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[0.68rem] text-[var(--faint)]">
              <span>
                {result.engine} · {result.char_count.toLocaleString()} characters
                {result.page_count > 1 ? ` · ${result.page_count} pages` : ''}
                {result.truncated ? ' · truncated' : ''}
              </span>
              <div className="flex gap-2">
                <button type="button" className="btn-ghost !px-3 !py-1.5 !text-[0.68rem]" onClick={copy}>
                  {copied ? <Check size={12} /> : <Copy size={12} />}
                  {copied ? 'Copied' : 'Copy'}
                </button>
                <button
                  type="button"
                  className="btn-ghost !px-3 !py-1.5 !text-[0.68rem]"
                  onClick={sendSummary}
                >
                  <Sparkles size={12} />
                  Summarize
                </button>
                <button type="button" className="btn-primary !px-3 !py-1.5 !text-[0.68rem]" onClick={sendQuestion}>
                  <Send size={12} />
                  Send to AI
                </button>
              </div>
            </div>
            <div className="document-text">{result.text.slice(0, 6000)}</div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
