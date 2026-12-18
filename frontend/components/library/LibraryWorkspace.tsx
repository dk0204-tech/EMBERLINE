'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, Search, Trash2, Upload } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate } from '@/lib/phase11-format';
import type { DocumentSearchResult, DocumentSummary } from '@/lib/types';

export function LibraryWorkspace() {
  const { token, ready } = useAuth();
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<DocumentSearchResult | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const data = await phase11Api.documents(token);
      setDocuments(data.documents);
      setSelected((current) => current.filter((id) => data.documents.some((doc) => doc.id === id)));
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
      if (ready) setLoading(false);
      return;
    }
    void load();
  }, [load, token, ready]);

  const upload = async (file: File | null) => {
    if (!file || !token || uploading) return;
    setUploading(true);
    setError(null);
    setMessage(null);
    try {
      const ingested = await phase11Api.ingestDocument(file, token);
      setMessage(
        ingested.duplicate
          ? `“${ingested.filename}” was already stored; existing document reused.`
          : `“${ingested.filename}” stored with ${ingested.page_count} page(s) and ${ingested.chunk_count} chunks.`,
      );
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const remove = async (doc: DocumentSummary) => {
    if (!token) return;
    if (!window.confirm(`Delete “${doc.filename}” and its indexed chunks? Projects using it will lose the reference.`)) {
      return;
    }
    try {
      await phase11Api.deleteDocument(doc.id, token);
      setMessage('Document deleted.');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const runSearch = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || searching || !query.trim()) return;
    if (documents.length === 0) {
      setError('Upload a document before searching.');
      return;
    }
    setSearching(true);
    setError(null);
    setResult(null);
    try {
      const ids = selected.length > 0 ? selected : documents.map((doc) => doc.id);
      const data = await api.searchDocuments(query.trim(), ids, token);
      setResult(data);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">Knowledge Library</span>
          <h1>Your documents, retrieved with sources.</h1>
          <p>
            Documents are owned by your account and retrieved with chunking, source references and
            lexical ranking. Semantic fusion is added only when the server has a configured embedding
            model; otherwise retrieval stays lexical and reports that method. Documents are never
            shared across accounts. Uploaded files are not added to training datasets.
          </p>
        </div>
        <div className="ws-row">
          <input
            ref={fileRef}
            type="file"
            id="library-upload"
            style={{ display: 'none' }}
            onChange={(event) => void upload(event.target.files?.[0] || null)}
            accept=".pdf,.txt,.md,.markdown,.docx,application/pdf,text/plain,text/markdown"
          />
          <button
            type="button"
            className="ws-btn primary"
            onClick={() => fileRef.current?.click()}
            disabled={uploading || !token}
          >
            <Upload size={14} /> {uploading ? 'Uploading and indexing…' : 'Upload document'}
          </button>
        </div>
      </div>

      {error ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{error}</div> : null}
      {message ? <div className="ws-ok" role="status" style={{ marginBottom: '1rem' }}>{message}</div> : null}

      <div className="ws-grid sidebar">
        <section className="ws-card">
          <div className="ws-card-head">
            <h2>Search within documents</h2>
            <span className="ws-badge">Lexical + optional semantic</span>
          </div>
          <form className="ws-form-stack" onSubmit={runSearch}>
            <div className="ws-field">
              <label htmlFor="library-query">Question or keywords</label>
              <input
                id="library-query"
                className="ws-input"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Ask across your owned documents…"
                maxLength={500}
              />
            </div>
            {documents.length > 0 ? (
              <div className="ws-field">
                <label>Search scope ({selected.length === 0 ? 'all documents' : `${selected.length} selected`})</label>
                <div className="ws-row" style={{ gap: '0.35rem' }}>
                  {documents.map((doc) => {
                    const activeDoc = selected.includes(doc.id);
                    return (
                      <button
                        key={doc.id}
                        type="button"
                        className="ws-btn sm"
                        aria-pressed={activeDoc}
                        style={activeDoc ? { borderColor: 'rgba(224,74,50,0.55)', color: '#ffb09c' } : undefined}
                        onClick={() =>
                          setSelected((current) =>
                            activeDoc ? current.filter((id) => id !== doc.id) : [...current, doc.id],
                          )
                        }
                      >
                        {doc.filename}
                      </button>
                    );
                  })}
                </div>
                <span className="hint">Leave none selected to search all of your documents.</span>
              </div>
            ) : null}
            <button type="submit" className="ws-btn primary" disabled={searching || !query.trim() || documents.length === 0}>
              <Search size={13} /> {searching ? 'Searching…' : 'Search documents'}
            </button>
          </form>

          {result ? (
            <div style={{ marginTop: '1.1rem' }}>
              <div className="ws-row between">
                <strong style={{ fontSize: '0.82rem' }}>Passages</strong>
                <span className="ws-faint">
                  {result.searched_documents} document(s) · {result.retrieval}
                </span>
              </div>
              {result.hits.length === 0 ? (
                <p className="ws-muted" style={{ marginTop: '0.6rem' }}>
                  No relevant passages were found in the searched documents.
                </p>
              ) : (
                <div className="ws-list" style={{ marginTop: '0.5rem' }}>
                  {result.hits.map((hit, index) => (
                    <div key={`${hit.document_id}-${hit.chunk_index}-${index}`} className="ws-list-row">
                      <div className="grow">
                        <strong>{hit.filename} · page {hit.page}</strong>
                        <p style={{ color: 'var(--ink)' }}>{hit.content}</p>
                        <p className="meta">Chunk {hit.chunk_index} · score {hit.score.toFixed(3)}</p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : null}
        </section>

        <section className="ws-card">
          <div className="ws-card-head">
            <h2>Owned documents</h2>
            <span className="ws-badge">{documents.length}</span>
          </div>
          <p className="ws-muted">
            To use a subset of these documents in project chat, attach them from a project page.
            Document references are shared, not duplicated.
          </p>
          {loading ? (
            <p className="ws-muted" style={{ marginTop: '0.8rem' }}>Loading documents…</p>
          ) : documents.length === 0 ? (
            <div className="ws-empty" style={{ marginTop: '0.8rem' }}>
              <FileText size={20} style={{ margin: '0 auto 0.5rem', color: 'var(--copper)' }} />
              <h3>No documents yet</h3>
              <p>Upload a PDF, Markdown or text file to index it for retrieval.</p>
              <button type="button" className="ws-btn primary" onClick={() => fileRef.current?.click()}>
                <Upload size={13} /> Upload document
              </button>
            </div>
          ) : (
            <div className="ws-list" style={{ marginTop: '0.5rem' }}>
              {documents.map((doc) => (
                <div key={doc.id} className="ws-list-row">
                  <FileText size={15} style={{ color: 'var(--faint)', marginTop: 3 }} />
                  <div className="grow">
                    <strong>{doc.filename}</strong>
                    <p className="meta">
                      {doc.mime} · {doc.page_count} pages · {doc.chunk_count} chunks · {doc.char_count.toLocaleString()} chars ·{' '}
                      {formatDate(doc.created_at)}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="ws-btn sm danger"
                    onClick={() => void remove(doc)}
                    aria-label={`Delete ${doc.filename}`}
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
