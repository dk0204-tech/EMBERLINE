'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, FolderPlus, Pencil, Search, Trash2, Upload, X } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate } from '@/lib/phase11-format';
import type { DocumentCollection } from '@/lib/phase11';
import type { DocumentSearchResult, DocumentSummary } from '@/lib/types';

export function LibraryWorkspace() {
  const { token, ready } = useAuth();
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [collections, setCollections] = useState<DocumentCollection[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<DocumentSearchResult | null>(null);
  const [newCollection, setNewCollection] = useState('');
  const [collectionBusy, setCollectionBusy] = useState<string | null>(null);
  const [editingCollection, setEditingCollection] = useState<string | null>(null);
  const [editingName, setEditingName] = useState('');
  const [activeCollection, setActiveCollection] = useState<string | null>(null);
  const [collectionQuery, setCollectionQuery] = useState('');
  const [collectionSearching, setCollectionSearching] = useState(false);
  const [collectionResult, setCollectionResult] = useState<DocumentSearchResult | null>(null);
  const [collectionMode, setCollectionMode] = useState<'lexical' | 'semantic' | 'hybrid'>('lexical');
  const [viewer, setViewer] = useState<{
    documentId: string;
    filename: string;
    page: number;
    status: string;
    pages: { page: number; text: string; method: string }[];
  } | null>(null);
  const [viewerError, setViewerError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const openDocument = async (documentId: string, filename: string, page = 1) => {
    if (!token) return;
    setViewerError(null);
    try {
      const data = await phase11Api.documentPages(documentId, token);
      setViewer({
        documentId,
        filename: data.filename || filename,
        page,
        status: data.indexing_status,
        pages: data.pages,
      });
    } catch (err) {
      setViewerError(errorMessage(err));
    }
  };

  const reindex = async (doc: DocumentSummary) => {
    if (!token || collectionBusy) return;
    setCollectionBusy(doc.id);
    setError(null);
    setMessage(null);
    try {
      await phase11Api.reindexDocument(doc.id, token);
      setMessage(`Re-indexed “${doc.filename}”. Missing chunks were embedded without duplicates.`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCollectionBusy(null);
    }
  };

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const [data, collectionData] = await Promise.all([
        phase11Api.documents(token),
        phase11Api.collections(token),
      ]);
      setDocuments(data.documents);
      setCollections(collectionData.collections);
      setSelected((current) => current.filter((id) => data.documents.some((doc) => doc.id === id)));
      setActiveCollection((current) =>
        current && collectionData.collections.some((item) => item.id === current) ? current : null,
      );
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

  useEffect(() => {
    if (!token) return;
    const params = new URLSearchParams(window.location.search);
    const collectionParam = params.get('collection');
    if (collectionParam && collections.some((item) => item.id === collectionParam)) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- deep link opens a collection once
      setActiveCollection((current) => current ?? collectionParam);
    }
    const docId = params.get('doc');
    if (docId && documents.some((doc) => doc.id === docId) && viewer?.documentId !== docId) {
      const target = documents.find((doc) => doc.id === docId);
      const page = Math.max(1, Number(params.get('page') || '1') || 1);
      if (target) void openDocument(docId, target.filename, page);
    }
    // openDocument is stable in behaviour for this one-shot deep link.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, documents, collections, viewer?.documentId]);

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

  // ------------------------------------------------------------ collections

  const createCollection = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || collectionBusy || !newCollection.trim()) return;
    setCollectionBusy('create');
    setError(null);
    setMessage(null);
    try {
      const created = await phase11Api.createCollection(token, newCollection.trim());
      setCollections((current) => [created, ...current]);
      setNewCollection('');
      setMessage(`Collection “${created.name}” created.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCollectionBusy(null);
    }
  };

  const saveRename = async (collection: DocumentCollection) => {
    if (!token || collectionBusy || !editingName.trim()) return;
    setCollectionBusy(collection.id);
    setError(null);
    try {
      const updated = await phase11Api.renameCollection(collection.id, token, editingName.trim());
      setCollections((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setEditingCollection(null);
      setEditingName('');
      setMessage('Collection renamed.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCollectionBusy(null);
    }
  };

  const removeCollection = async (collection: DocumentCollection) => {
    if (!token || collectionBusy) return;
    if (!window.confirm(`Delete collection “${collection.name}”? Your documents are not deleted.`)) return;
    setCollectionBusy(collection.id);
    setError(null);
    try {
      await phase11Api.deleteCollection(collection.id, token);
      setCollections((current) => current.filter((item) => item.id !== collection.id));
      if (activeCollection === collection.id) {
        setActiveCollection(null);
        setCollectionResult(null);
        setCollectionQuery('');
      }
      setMessage('Collection deleted. Documents were kept.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCollectionBusy(null);
    }
  };

  const addSelectedToCollection = async (collection: DocumentCollection) => {
    if (!token || collectionBusy) return;
    const ids = selected.filter((id) => !collection.document_ids.includes(id));
    if (ids.length === 0) return;
    setCollectionBusy(collection.id);
    setError(null);
    try {
      const updated = await phase11Api.addCollectionDocuments(collection.id, token, ids);
      setCollections((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setMessage(`Added ${ids.length} document(s) to “${updated.name}”.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCollectionBusy(null);
    }
  };

  const removeDocumentFromCollection = async (collection: DocumentCollection, documentId: string) => {
    if (!token || collectionBusy) return;
    setCollectionBusy(collection.id);
    setError(null);
    try {
      const updated = await phase11Api.removeCollectionDocuments(collection.id, token, [documentId]);
      setCollections((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setMessage('Document removed from the collection. The document is kept.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCollectionBusy(null);
    }
  };

  const runCollectionSearch = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || !activeCollection || collectionSearching || collectionQuery.trim().length < 2) return;
    setCollectionSearching(true);
    setError(null);
    setCollectionResult(null);
    try {
      const data =
        collectionMode === 'lexical'
          ? await phase11Api.searchCollection(activeCollection, token, collectionQuery.trim())
          : await phase11Api.searchCollection(activeCollection, token, collectionQuery.trim(), collectionMode);
      setCollectionResult(data);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCollectionSearching(false);
    }
  };

  const activeCollectionName =
    collections.find((item) => item.id === activeCollection)?.name ?? 'collection';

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
      {viewerError ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{viewerError}</div> : null}

      {viewer ? (
        <section className="ws-card" style={{ marginBottom: '1rem' }} aria-label="Document source viewer">
          <div className="ws-card-head">
            <h2>
              {viewer.filename} · page {viewer.page}
            </h2>
            <div className="ws-row">
              <span className="ws-badge">{viewer.status.replace('_', ' ')}</span>
              <button type="button" className="ws-btn sm" onClick={() => setViewer(null)}>
                Close
              </button>
            </div>
          </div>
          {viewer.pages.length === 0 ? (
            <p className="ws-muted">No indexed text is available for this document.</p>
          ) : (
            <div className="ws-list">
              {viewer.pages.map((page) => (
                <div
                  key={page.page}
                  id={`page-${viewer.documentId}-${page.page}`}
                  className="ws-list-row"
                  style={page.page === viewer.page ? { background: 'rgba(224,74,50,0.06)' } : undefined}
                >
                  <div className="grow">
                    <strong>Page {page.page}</strong>
                    <p style={{ whiteSpace: 'pre-wrap' }}>{page.text}</p>
                  </div>
                </div>
              ))}
            </div>
          )}
          <p className="ws-faint" style={{ marginTop: '0.6rem' }}>
            Source text is shown only to its owner. Citations open this viewer at the cited page.
          </p>
        </section>
      ) : null}

      <div className="ws-grid split">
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
                <span className="hint">Leave none selected to search all of your documents. Select documents to add them to a collection.</span>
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
                  {result.retrieval_metadata?.duration_ms !== undefined
                    ? ` · ${String(result.retrieval_metadata.duration_ms)} ms`
                    : ''}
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
                        <button
                          type="button"
                          className="ws-link"
                          style={{ fontWeight: 500, fontSize: '0.8rem' }}
                          onClick={() => void openDocument(hit.document_id, hit.filename, hit.page)}
                        >
                          {hit.filename} · page {hit.page}
                        </button>
                        <p style={{ color: 'var(--ink)' }}>{hit.content}</p>
                        <p className="meta">
                          Chunk {hit.chunk_index} · score {hit.score.toFixed(3)} · method {result.retrieval}
                        </p>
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
                    <strong>
                      <button
                        type="button"
                        className="ws-link"
                        aria-label={`Open ${doc.filename}`}
                        onClick={() => void openDocument(doc.id, doc.filename)}>
                        {doc.filename}
                      </button>
                    </strong>
                    <p className="meta">
                      {doc.mime} · {doc.page_count} pages · {doc.chunk_count} chunks · {doc.char_count.toLocaleString()} chars ·{' '}
                      {formatDate(doc.created_at)}
                    </p>
                    <p className="meta">
                      <span
                        className={`ws-badge ${doc.indexing_status === 'failed' ? 'hot' : doc.indexing_status === 'partially_indexed' ? 'warn' : doc.indexing_status === 'indexed' ? 'ok' : ''}`}
                      >
                        {(doc.indexing_status || 'indexed').replace('_', ' ')}
                      </span>{' '}
                      {doc.indexing_status === 'failed'
                        ? `Not available for retrieval${doc.indexing_error ? `: ${doc.indexing_error}` : '.'}`
                        : doc.chunk_count === 0
                          ? 'No chunks indexed — upload may have failed.'
                          : doc.indexing_status === 'partially_indexed'
                            ? 'Only part of this document was indexed. Truncated sections are not retrievable.'
                            : 'Available for retrieval.'}
                    </p>
                  </div>
                  {doc.indexing_status === 'failed' || doc.indexing_status === 'partially_indexed' ? (
                    <button
                      type="button"
                      className="ws-btn sm"
                      disabled={collectionBusy === doc.id}
                      onClick={() => void reindex(doc)}
                      title="Retry embedding for missing chunks"
                    >
                      Retry
                    </button>
                  ) : null}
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

      <section className="ws-card" style={{ marginTop: '1rem' }} aria-labelledby="library-collections">
        <div className="ws-card-head">
          <h2 id="library-collections">Collections</h2>
          <span className="ws-badge">{collections.length}</span>
        </div>
        <p className="ws-muted">
          Group your own documents into a named collection to scope retrieval. Collections store
          references only. Deleting a collection never deletes the documents. Select documents above
          to add them to a collection.
        </p>

        <form className="ws-row" style={{ marginTop: '0.9rem', alignItems: 'flex-end', gap: '0.6rem', flexWrap: 'wrap' }} onSubmit={createCollection}>
          <div className="ws-field" style={{ flex: '1 1 220px', margin: 0 }}>
            <label htmlFor="collection-name">New collection name</label>
            <input
              id="collection-name"
              className="ws-input"
              value={newCollection}
              onChange={(event) => setNewCollection(event.target.value)}
              placeholder="For example: Contract review"
              maxLength={120}
              disabled={!token || collectionBusy === 'create'}
            />
          </div>
          <button
            type="submit"
            className="ws-btn primary"
            disabled={!token || collectionBusy === 'create' || !newCollection.trim()}
          >
            <FolderPlus size={13} /> {collectionBusy === 'create' ? 'Creating…' : 'Create collection'}
          </button>
        </form>

        {loading ? (
          <p className="ws-muted" style={{ marginTop: '0.9rem' }}>Loading collections…</p>
        ) : collections.length === 0 ? (
          <p className="ws-muted" style={{ marginTop: '0.9rem' }}>No collections yet. Create one, then add your documents.</p>
        ) : (
          <div className="ws-collection-list">
            {collections.map((collection) => {
              const inCollection = documents.filter((doc) => collection.document_ids.includes(doc.id));
              const addable = selected.filter((id) => !collection.document_ids.includes(id)).length;
              const isActive = activeCollection === collection.id;
              const busy = collectionBusy === collection.id;
              return (
                <div key={collection.id} className="ws-collection">
                  <div className="ws-row between" style={{ gap: '0.6rem', flexWrap: 'wrap', alignItems: 'center' }}>
                    {editingCollection === collection.id ? (
                      <form
                        className="ws-row"
                        style={{ gap: '0.4rem', alignItems: 'center' }}
                        onSubmit={(event) => {
                          event.preventDefault();
                          void saveRename(collection);
                        }}
                      >
                        <input
                          aria-label="Collection name"
                          className="ws-input"
                          value={editingName}
                          onChange={(event) => setEditingName(event.target.value)}
                          maxLength={120}
                          disabled={busy}
                        />
                        <button type="submit" className="ws-btn sm primary" disabled={busy || !editingName.trim()}>
                          {busy ? 'Saving…' : 'Save'}
                        </button>
                        <button
                          type="button"
                          className="ws-btn sm"
                          onClick={() => {
                            setEditingCollection(null);
                            setEditingName('');
                          }}
                        >
                          Cancel
                        </button>
                      </form>
                    ) : (
                      <strong style={{ fontSize: '0.85rem' }}>
                        {collection.name}{' '}
                        <span className="ws-faint">· {collection.document_ids.length} document(s)</span>
                      </strong>
                    )}
                    <div className="ws-row" style={{ gap: '0.35rem', flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        className="ws-btn sm"
                        disabled={busy || addable === 0}
                        onClick={() => void addSelectedToCollection(collection)}
                      >
                        Add selected{addable > 0 ? ` (${addable})` : ''}
                      </button>
                      <button
                        type="button"
                        className="ws-btn sm"
                        disabled={busy}
                        onClick={() => {
                          setEditingCollection(collection.id);
                          setEditingName(collection.name);
                        }}
                        aria-label={`Rename ${collection.name}`}
                      >
                        <Pencil size={12} />
                      </button>
                      <button
                        type="button"
                        className="ws-btn sm"
                        aria-pressed={isActive}
                        onClick={() => {
                          setActiveCollection(isActive ? null : collection.id);
                          setCollectionResult(null);
                          setCollectionQuery('');
                        }}
                      >
                        <Search size={12} /> {isActive ? 'Searching here' : 'Search collection'}
                      </button>
                      <button
                        type="button"
                        className="ws-btn sm danger"
                        disabled={busy}
                        onClick={() => void removeCollection(collection)}
                        aria-label={`Delete ${collection.name}`}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>

                  {inCollection.length > 0 ? (
                    <div className="ws-row" style={{ gap: '0.35rem', marginTop: '0.55rem', flexWrap: 'wrap' }}>
                      {inCollection.map((doc) => (
                        <span key={doc.id} className="ws-tag">
                          {doc.filename}
                          <button
                            type="button"
                            onClick={() => void removeDocumentFromCollection(collection, doc.id)}
                            disabled={busy}
                            aria-label={`Remove ${doc.filename} from ${collection.name}`}
                          >
                            <X size={11} />
                          </button>
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="ws-faint" style={{ marginTop: '0.45rem' }}>
                      No documents in this collection yet. Select documents above, then choose “Add selected”.
                    </p>
                  )}

                  {isActive ? (
                    <div style={{ marginTop: '0.8rem' }}>
                      <form className="ws-row" style={{ gap: '0.5rem', flexWrap: 'wrap', alignItems: 'flex-end' }} onSubmit={runCollectionSearch}>
                        <div className="ws-field" style={{ flex: '1 1 220px', margin: 0 }}>
                          <label htmlFor={`collection-search-${collection.id}`}>
                            Search inside “{collection.name}”
                          </label>
                          <input
                            id={`collection-search-${collection.id}`}
                            className="ws-input"
                            value={collectionQuery}
                            onChange={(event) => setCollectionQuery(event.target.value)}
                            placeholder="Ask only the documents in this collection…"
                            maxLength={1000}
                          />
                        </div>
                        <div className="ws-field" style={{ flex: '0 0 130px', margin: 0 }}>
                          <label htmlFor={`collection-mode-${collection.id}`}>Retrieval mode</label>
                          <select
                            id={`collection-mode-${collection.id}`}
                            className="ws-select"
                            value={collectionMode}
                            onChange={(event) => setCollectionMode(event.target.value as 'lexical' | 'semantic' | 'hybrid')}
                          >
                            <option value="lexical">Lexical</option>
                            <option value="hybrid">Hybrid</option>
                            <option value="semantic">Semantic</option>
                          </select>
                        </div>
                        <button
                          type="submit"
                          className="ws-btn primary"
                          disabled={collectionSearching || collectionQuery.trim().length < 2}
                        >
                          <Search size={13} /> {collectionSearching ? 'Searching…' : 'Search collection'}
                        </button>
                      </form>
                      {collectionResult ? (
                        <div style={{ marginTop: '0.7rem' }}>
                          <div className="ws-row between">
                            <strong style={{ fontSize: '0.8rem' }}>Collection passages</strong>
                            <span className="ws-faint">
                              {collectionResult.searched_documents} document(s) · {collectionResult.retrieval}
                              {collectionResult.retrieval_metadata?.fallback_reason
                                ? ` · fallback: ${String(collectionResult.retrieval_metadata.fallback_reason)}`
                                : ''}
                            </span>
                          </div>
                          {collectionResult.hits.length === 0 ? (
                            <p className="ws-muted" style={{ marginTop: '0.5rem' }}>
                              No relevant passages were found in “{collection.name}”.
                            </p>
                          ) : (
                            <div className="ws-list" style={{ marginTop: '0.4rem' }}>
                              {collectionResult.hits.map((hit, index) => (
                                <div key={`${hit.document_id}-${hit.chunk_index}-${index}`} className="ws-list-row">
                                  <div className="grow">
                                    <button
                                      type="button"
                                      className="ws-link"
                                      style={{ fontWeight: 500, fontSize: '0.8rem' }}
                                      onClick={() => void openDocument(hit.document_id, hit.filename, hit.page)}
                                    >
                                      {hit.filename} · page {hit.page}
                                    </button>
                                    <p style={{ color: 'var(--ink)' }}>{hit.content}</p>
                                    <p className="meta">
                                      Chunk {hit.chunk_index} · score {hit.score.toFixed(3)} · method{' '}
                                      {collectionResult.retrieval}
                                    </p>
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
        {activeCollection ? (
          <p className="ws-faint" style={{ marginTop: '0.6rem' }}>
            Collection search reports its actual method. Lexical always works. Hybrid and semantic
            fall back to lexical and say so when no embedding model is configured. Search “{activeCollectionName}” above.
          </p>
        ) : null}
      </section>
    </div>
  );
}
