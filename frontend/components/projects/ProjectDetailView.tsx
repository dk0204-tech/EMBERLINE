'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Archive, ArchiveRestore, MessageSquarePlus, Paperclip, Plus, Save, Trash2, X } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate } from '@/lib/phase11-format';
import type { ProjectDetail } from '@/lib/phase11';
import type { DocumentSummary, ModelInfo } from '@/lib/types';

export function ProjectDetailView({ projectId }: { projectId: string }) {
  const router = useRouter();
  const { token, ready } = useAuth();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [allDocs, setAllDocs] = useState<DocumentSummary[]>([]);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [note, setNote] = useState('');
  const [noteBusy, setNoteBusy] = useState(false);
  const [editingMemory, setEditingMemory] = useState<string | null>(null);
  const [memoryDraft, setMemoryDraft] = useState('');
  const [edit, setEdit] = useState({
    name: '',
    description: '',
    icon: 'folder',
    instructions: '',
    preferred_model: '',
  });

  const applyProject = useCallback((data: ProjectDetail) => {
    setProject(data);
    setEdit({
      name: data.name,
      description: data.description,
      icon: data.icon || 'folder',
      instructions: data.instructions || '',
      preferred_model: data.preferred_model || '',
    });
  }, []);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const data = await phase11Api.project(projectId, token);
      applyProject(data);
      setError(null);
      const docs = await api.documents(token).catch(() => ({ documents: [] }));
      setAllDocs(docs.documents);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [projectId, token, applyProject]);

  useEffect(() => {
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
      if (ready) setLoading(false);
      return;
    }
    void load();
    api.models().then((data) => setModels(data.models.filter((item) => item.execution_mode !== 'local'))).catch(() => undefined);
  }, [load, token, ready]);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || !project || saving) return;
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      await phase11Api.updateProject(project.id, token, {
        name: edit.name.trim() || project.name,
        description: edit.description,
        icon: edit.icon,
        instructions: edit.instructions,
        preferred_model: edit.preferred_model || null,
      });
      await load();
      setMessage('Project saved.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const toggleArchive = async () => {
    if (!token || !project) return;
    try {
      await phase11Api.updateProject(project.id, token, { archived: !project.archived });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const deleteProject = async () => {
    if (!token || !project || deleting) return;
    setDeleting(true);
    try {
      await phase11Api.deleteProject(project.id, token);
      router.replace('/projects');
      router.refresh();
    } catch (err) {
      setError(errorMessage(err));
      setDeleting(false);
    }
  };

  const attach = async (documentId: string) => {
    if (!token || !project) return;
    try {
      const updated = await phase11Api.attachProjectDocuments(project.id, token, [documentId]);
      applyProject(updated);
      setMessage('Document attached. Only owned documents in this project can enter its context.');
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const detach = async (documentId: string) => {
    if (!token || !project) return;
    try {
      const updated = await phase11Api.detachProjectDocument(project.id, documentId, token);
      applyProject(updated);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const addNote = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || !project || !note.trim() || noteBusy) return;
    setNoteBusy(true);
    setError(null);
    try {
      await phase11Api.createMemory(token, {
        content: note.trim(),
        scope: 'project',
        project_id: project.id,
        source: 'project-note',
      });
      setNote('');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setNoteBusy(false);
    }
  };

  const saveMemory = async (id: string) => {
    if (!token || !memoryDraft.trim()) return;
    try {
      await phase11Api.updateMemory(id, token, memoryDraft.trim());
      setEditingMemory(null);
      setMemoryDraft('');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const deleteMemory = async (id: string) => {
    if (!token) return;
    try {
      await phase11Api.deleteMemory(id, token);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  if (loading) {
    return (
      <div className="ws-content">
        <div className="ws-card" aria-busy="true"><p className="ws-muted">Loading project…</p></div>
      </div>
    );
  }

  if (!project) {
    return (
      <div className="ws-content">
        <div className="ws-card">
          <h2>Project unavailable</h2>
          <p className="ws-muted" style={{ marginTop: '0.5rem' }}>{error || 'This project could not be loaded.'}</p>
          <Link href="/projects" className="ws-btn" style={{ marginTop: '0.8rem', textDecoration: 'none' }}>
            Back to projects
          </Link>
        </div>
      </div>
    );
  }

  const attachedIds = new Set(project.documents.map((doc) => doc.id));
  const available = allDocs.filter((doc) => !attachedIds.has(doc.id));

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">
            <Link href="/projects" style={{ color: 'inherit', textDecoration: 'none' }}>Projects</Link> / {project.icon}
          </span>
          <h1>{project.name}</h1>
          <p>{project.description || 'No description yet. Edit the project to add one.'}</p>
        </div>
        <div className="ws-row">
          <Link href={`/chat?project=${project.id}`} className="ws-btn primary" style={{ textDecoration: 'none' }}>
            <MessageSquarePlus size={14} /> Chat in this project
          </Link>
          <button type="button" className="ws-btn" onClick={() => void toggleArchive()}>
            {project.archived ? <ArchiveRestore size={13} /> : <Archive size={13} />}
            {project.archived ? 'Restore' : 'Archive'}
          </button>
          <button type="button" className="ws-btn danger" onClick={() => setDeleteOpen(true)}>
            <Trash2 size={13} /> Delete
          </button>
        </div>
      </div>

      {project.archived ? (
        <div className="ws-note" style={{ marginBottom: '1rem' }}>
          This project is archived. Its data is preserved and it can be restored, but it is hidden
          from the active project list.
        </div>
      ) : null}
      {error ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{error}</div> : null}
      {message ? <div className="ws-ok" role="status" style={{ marginBottom: '1rem' }}>{message}</div> : null}

      <div className="ws-grid sidebar">
        <div className="ws-grid" style={{ gap: '1rem' }}>
          <section className="ws-card">
            <div className="ws-card-head"><h2>Project settings</h2></div>
            <form className="ws-form-stack" onSubmit={save}>
              <div className="ws-field">
                <label htmlFor="detail-name">Name</label>
                <input
                  id="detail-name"
                  className="ws-input"
                  value={edit.name}
                  onChange={(event) => setEdit({ ...edit, name: event.target.value })}
                  maxLength={120}
                />
              </div>
              <div className="ws-field">
                <label htmlFor="detail-desc">Description</label>
                <textarea
                  id="detail-desc"
                  className="ws-textarea"
                  value={edit.description}
                  onChange={(event) => setEdit({ ...edit, description: event.target.value })}
                  maxLength={2000}
                  style={{ minHeight: 64 }}
                />
              </div>
              <div className="ws-field">
                <label htmlFor="detail-icon">Icon</label>
                <select
                  id="detail-icon"
                  className="ws-select"
                  value={edit.icon}
                  onChange={(event) => setEdit({ ...edit, icon: event.target.value })}
                >
                  {['folder', 'flask', 'code', 'book', 'briefcase', 'sparkles'].map((icon) => (
                    <option key={icon} value={icon}>{icon}</option>
                  ))}
                </select>
              </div>
              <div className="ws-field">
                <label htmlFor="detail-model">Preferred model</label>
                <select
                  id="detail-model"
                  className="ws-select"
                  value={edit.preferred_model}
                  onChange={(event) => setEdit({ ...edit, preferred_model: event.target.value })}
                >
                  <option value="">No preferred model</option>
                  {edit.preferred_model && !models.some((item) => item.id === edit.preferred_model) ? (
                    <option value={edit.preferred_model}>{edit.preferred_model} (current)</option>
                  ) : null}
                  {models.map((item) => (
                    <option key={item.id} value={item.id}>{item.label}{item.identity ? ` · ${item.identity}` : ''}</option>
                  ))}
                </select>
                <span className="hint">Preselected in project chat when you have not chosen a model manually.</span>
              </div>
              <div className="ws-field">
                <label htmlFor="detail-instructions">Project instructions</label>
                <textarea
                  id="detail-instructions"
                  className="ws-textarea"
                  value={edit.instructions}
                  onChange={(event) => setEdit({ ...edit, instructions: event.target.value })}
                  maxLength={4000}
                  placeholder="Instructions applied only when this project is active."
                />
                <span className="hint">{edit.instructions.length}/4000 · Isolated to this project.</span>
              </div>
              <div className="ws-row">
                <button type="submit" className="ws-btn primary" disabled={saving}>
                  <Save size={13} /> {saving ? 'Saving…' : 'Save project'}
                </button>
              </div>
            </form>
          </section>

          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Project memory</h2>
              <span className="ws-badge">{project.memory.length} notes</span>
            </div>
            <p className="ws-muted">
              Project notes apply only when this project is active and only if memory is enabled in
              your account preferences. They never become global memory or training data.
            </p>
            <form className="ws-form-stack" style={{ marginTop: '0.8rem' }} onSubmit={addNote}>
              <textarea
                className="ws-textarea"
                value={note}
                onChange={(event) => setNote(event.target.value)}
                maxLength={2000}
                placeholder="Add a decision, definition or reference for this project…"
                style={{ minHeight: 64 }}
                aria-label="New project memory note"
              />
              <div className="ws-row between">
                <span className="ws-faint">Stored as a project-scoped memory entry.</span>
                <button type="submit" className="ws-btn sm" disabled={noteBusy || !note.trim()}>
                  <Plus size={12} /> {noteBusy ? 'Adding…' : 'Add note'}
                </button>
              </div>
            </form>
            {project.memory.length === 0 ? (
              <p className="ws-faint" style={{ marginTop: '0.8rem' }}>No project memory notes yet.</p>
            ) : (
              <div className="ws-list" style={{ marginTop: '0.6rem' }}>
                {project.memory.map((entry) => (
                  <div key={entry.id} className="ws-list-row">
                    <div className="grow">
                      {editingMemory === entry.id ? (
                        <div className="ws-form-stack">
                          <textarea
                            className="ws-textarea"
                            value={memoryDraft}
                            onChange={(event) => setMemoryDraft(event.target.value)}
                            style={{ minHeight: 60 }}
                            maxLength={2000}
                          />
                          <div className="ws-row">
                            <button type="button" className="ws-btn sm primary" onClick={() => void saveMemory(entry.id)}>Save</button>
                            <button type="button" className="ws-btn sm" onClick={() => setEditingMemory(null)}>Cancel</button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <p style={{ color: 'var(--ink)' }}>{entry.content}</p>
                          <p className="meta">Source: {entry.source} · Updated {formatDate(entry.updated_at)}</p>
                        </>
                      )}
                    </div>
                    {editingMemory !== entry.id ? (
                      <div className="ws-row" style={{ gap: '0.2rem' }}>
                        <button
                          type="button"
                          className="ws-btn sm"
                          onClick={() => { setEditingMemory(entry.id); setMemoryDraft(entry.content); }}
                        >
                          Edit
                        </button>
                        <button type="button" className="ws-btn sm danger" onClick={() => void deleteMemory(entry.id)} aria-label="Delete memory note">
                          <X size={12} />
                        </button>
                      </div>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        <div className="ws-grid" style={{ gap: '1rem' }}>
          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Project documents</h2>
              <span className="ws-badge">{project.documents.length} attached</span>
            </div>
            <p className="ws-muted">
              Project chat uses only these owned documents for retrieval. Attaching a document reuses
              the existing document reference; files are not duplicated.
            </p>
            {project.documents.length === 0 ? (
              <p className="ws-faint" style={{ marginTop: '0.7rem' }}>No documents attached. Project chat will not retrieve personal documents until one is attached.</p>
            ) : (
              <div className="ws-list" style={{ marginTop: '0.5rem' }}>
                {project.documents.map((doc) => (
                  <div key={doc.id} className="ws-list-row">
                    <div className="grow">
                      <strong>{doc.filename}</strong>
                      <p className="meta">{doc.page_count} pages · {doc.chunk_count} chunks · {formatDate(doc.created_at)}</p>
                    </div>
                    <button type="button" className="ws-btn sm" onClick={() => void detach(doc.id)}>Detach</button>
                  </div>
                ))}
              </div>
            )}
            <div style={{ marginTop: '0.9rem' }}>
              <span className="ws-label">Attach an owned document</span>
              {available.length === 0 ? (
                <p className="ws-faint" style={{ marginTop: '0.4rem' }}>
                  {allDocs.length === 0
                    ? 'Upload documents in Knowledge Library or chat first.'
                    : 'All of your documents are already attached to this project.'}
                </p>
              ) : (
                <div className="ws-list" style={{ marginTop: '0.3rem' }}>
                  {available.map((doc) => (
                    <div key={doc.id} className="ws-list-row">
                      <div className="grow">
                        <strong>{doc.filename}</strong>
                        <p className="meta">{doc.page_count} pages</p>
                      </div>
                      <button type="button" className="ws-btn sm" onClick={() => void attach(doc.id)}>
                        <Paperclip size={12} /> Attach
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>

          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Project conversations</h2>
              <span className="ws-badge">{project.conversations.length}</span>
            </div>
            {project.conversations.length === 0 ? (
              <div className="ws-empty">
                <h3>No conversations in this project</h3>
                <p>Start a chat from here so the project instructions and attached documents apply.</p>
                <Link href={`/chat?project=${project.id}`} className="ws-btn primary" style={{ textDecoration: 'none' }}>
                  <MessageSquarePlus size={13} /> New project chat
                </Link>
              </div>
            ) : (
              <div className="ws-list">
                {project.conversations.map((conversation) => (
                  <Link
                    key={conversation.id}
                    href={`/chat?project=${project.id}`}
                    className="ws-list-row"
                    style={{ textDecoration: 'none' }}
                  >
                    <div className="grow">
                      <strong>{conversation.title}</strong>
                      <p className="meta">{conversation.model || 'Model not recorded'} · {formatDate(conversation.updated_at)}</p>
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      {deleteOpen ? (
        <div className="ws-modal-backdrop" role="presentation" onClick={() => !deleting && setDeleteOpen(false)}>
          <div className="ws-modal" role="dialog" aria-modal="true" aria-labelledby="delete-project-title" onClick={(event) => event.stopPropagation()}>
            <div className="ws-modal-head">
              <div>
                <h2 id="delete-project-title">Delete “{project.name}”?</h2>
                <p>
                  The project, its document links and its project memory are removed. Conversations,
                  documents and global memory remain in your account.
                </p>
              </div>
            </div>
            <div className="ws-row between">
              <span />
              <div className="ws-row">
                <button type="button" className="ws-btn" onClick={() => setDeleteOpen(false)} disabled={deleting}>Cancel</button>
                <button type="button" className="ws-btn danger" onClick={() => void deleteProject()} disabled={deleting}>
                  {deleting ? 'Deleting…' : 'Delete project'}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
