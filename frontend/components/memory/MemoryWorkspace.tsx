'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { Brain, Plus, Trash2 } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate } from '@/lib/phase11-format';
import type { MemoryEntry, ProjectSummary } from '@/lib/phase11';

export function MemoryWorkspace() {
  const { token, ready } = useAuth();
  // Memory is off by default until the server profile confirms the user's setting.
  const [enabled, setEnabled] = useState(false);
  const [entries, setEntries] = useState<MemoryEntry[]>([]);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [content, setContent] = useState('');
  const [scope, setScope] = useState<'global' | 'project'>('global');
  const [projectId, setProjectId] = useState('');
  const [busy, setBusy] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editContent, setEditContent] = useState('');
  const [filterScope, setFilterScope] = useState<'all' | 'global' | 'project'>('all');

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const data = await phase11Api.memory(token);
      setEntries(data.entries);
      setEnabled(Boolean(data.memory_enabled));
      const projectData = await phase11Api.projects(token, true).catch(() => ({ projects: [] }));
      setProjects(projectData.projects);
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

  const toggleMemory = async () => {
    if (!token) return;
    setError(null);
    try {
      const updated = await phase11Api.updateProfile(token, {
        preferences: { memory_enabled: !enabled },
      });
      setEnabled(Boolean(updated.preferences.memory_enabled));
      setMessage(updated.preferences.memory_enabled ? 'Memory is now enabled.' : 'Memory is disabled. Saved notes are kept but not included in chat.');
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const addEntry = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || busy || !content.trim()) return;
    if (scope === 'project' && !projectId) {
      setError('Choose a project for project memory.');
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await phase11Api.createMemory(token, {
        content: content.trim(),
        scope,
        project_id: scope === 'project' ? projectId : null,
        source: 'manual',
      });
      setContent('');
      setMessage('Memory entry saved. It is used only when memory is enabled.');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const saveEdit = async (id: string) => {
    if (!token || !editContent.trim()) return;
    try {
      await phase11Api.updateMemory(id, token, editContent.trim());
      setEditingId(null);
      setEditContent('');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const removeEntry = async (entry: MemoryEntry) => {
    if (!token) return;
    if (!window.confirm('Delete this memory entry? This cannot be undone.')) return;
    try {
      await phase11Api.deleteMemory(entry.id, token);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const clearAll = async () => {
    if (!token) return;
    if (!window.confirm('Clear ALL saved memory entries for your account? This cannot be undone.')) return;
    try {
      const result = await phase11Api.clearMemory(token, 'all');
      setMessage(`Cleared ${result.deleted} memory entr${result.deleted === 1 ? 'y' : 'ies'}.`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const filtered = entries.filter((entry) => filterScope === 'all' || entry.scope === filterScope);
  const projectName = (id: string | null) => projects.find((item) => item.id === id)?.name || 'Project';

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">Knowledge and memory</span>
          <h1>Memory you control.</h1>
          <p>
            Save preferences, definitions and project notes explicitly. Memory is never used to train
            models, is not built from private conversations automatically, and can be edited or
            deleted at any time.
          </p>
        </div>
        <Link href="/projects" className="ws-btn" style={{ textDecoration: 'none' }}>
          Manage project memory
        </Link>
      </div>

      {error ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{error}</div> : null}
      {message ? <div className="ws-ok" role="status" style={{ marginBottom: '1rem' }}>{message}</div> : null}

      <section className="ws-card" style={{ marginBottom: '1rem' }}>
        <div className="ws-row between">
          <div>
            <strong style={{ fontSize: '0.88rem' }}>
              Memory {loading ? 'loading…' : enabled ? 'enabled' : 'disabled'}
            </strong>
            <p className="ws-muted">
              When enabled, your saved global notes and the active project&apos;s notes are added to chat
              context with lower priority than system rules. Turn off to exclude all memory from chat.
            </p>
          </div>
          <button
            type="button"
            className="toggle"
            data-on={enabled}
            aria-pressed={enabled}
            aria-label="Toggle memory"
            onClick={() => void toggleMemory()}
            disabled={!token || loading}
          />
        </div>
        <div className="ws-note" style={{ marginTop: '0.8rem' }}>
          Memory is separate from Model Forge datasets. Saving a preference here never adds it to a
          training dataset. Forge datasets require a confirmed source and license.
        </div>
      </section>

      <div className="ws-grid sidebar">
        <section className="ws-card">
          <div className="ws-card-head">
            <h2>Add a memory</h2>
            <Brain size={15} style={{ color: 'var(--copper)' }} />
          </div>
          <form className="ws-form-stack" onSubmit={addEntry}>
            <div className="ws-field">
              <label htmlFor="memory-content">Content</label>
              <textarea
                id="memory-content"
                className="ws-textarea"
                value={content}
                onChange={(event) => setContent(event.target.value)}
                maxLength={2000}
                placeholder="e.g. Prefer concise answers in British English. Project codename is ORION."
                required
              />
              <span className="hint">{content.length}/2000 · Do not store passwords, keys or sensitive personal data.</span>
            </div>
            <div className="ws-grid two" style={{ gap: '0.6rem' }}>
              <div className="ws-field">
                <label htmlFor="memory-scope">Scope</label>
                <select
                  id="memory-scope"
                  className="ws-select"
                  value={scope}
                  onChange={(event) => setScope(event.target.value as 'global' | 'project')}
                >
                  <option value="global">Account memory (all chats)</option>
                  <option value="project">Project memory (one project)</option>
                </select>
              </div>
              {scope === 'project' ? (
                <div className="ws-field">
                  <label htmlFor="memory-project">Project</label>
                  <select
                    id="memory-project"
                    className="ws-select"
                    value={projectId}
                    onChange={(event) => setProjectId(event.target.value)}
                  >
                    <option value="">Choose a project</option>
                    {projects.map((project) => (
                      <option key={project.id} value={project.id}>{project.name}</option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="ws-field">
                  <label>Source</label>
                  <input className="ws-input" value="Manual entry" readOnly disabled />
                </div>
              )}
            </div>
            <button type="submit" className="ws-btn primary" disabled={busy || !token || !content.trim()}>
              <Plus size={13} /> {busy ? 'Saving…' : 'Save memory entry'}
            </button>
          </form>
        </section>

        <section className="ws-card">
          <div className="ws-card-head">
            <h2>Saved memory</h2>
            <span className="ws-badge">{entries.length} entries</span>
          </div>
          <div className="ws-row between" style={{ marginBottom: '0.7rem' }}>
            <div className="ws-row" style={{ gap: '0.3rem' }}>
              {(['all', 'global', 'project'] as const).map((value) => (
                <button
                  key={value}
                  type="button"
                  className="ws-btn sm"
                  aria-pressed={filterScope === value}
                  style={filterScope === value ? { borderColor: 'rgba(224,74,50,0.55)', color: '#ffb09c' } : undefined}
                  onClick={() => setFilterScope(value)}
                >
                  {value === 'all' ? 'All' : value === 'global' ? 'Account' : 'Project'}
                </button>
              ))}
            </div>
            {entries.length > 0 ? (
              <button type="button" className="ws-btn sm danger" onClick={() => void clearAll()}>
                <Trash2 size={12} /> Clear all memory
              </button>
            ) : null}
          </div>

          {loading ? (
            <p className="ws-muted">Loading memory…</p>
          ) : filtered.length === 0 ? (
            <div className="ws-empty">
              <h3>No memory entries</h3>
              <p>
                Add a note on the left, or project notes from a project page. Nothing is collected
                automatically from conversations.
              </p>
            </div>
          ) : (
            <div className="ws-list">
              {filtered.map((entry) => (
                <div key={entry.id} className="ws-list-row">
                  <div className="grow">
                    <div className="ws-row" style={{ gap: '0.35rem', marginBottom: '0.3rem' }}>
                      <span className={`ws-badge ${entry.scope === 'global' ? '' : 'hot'}`}>
                        {entry.scope === 'global' ? 'Account' : `Project · ${projectName(entry.project_id)}`}
                      </span>
                      <span className="ws-badge">Source: {entry.source}</span>
                    </div>
                    {editingId === entry.id ? (
                      <div className="ws-form-stack">
                        <textarea
                          className="ws-textarea"
                          value={editContent}
                          onChange={(event) => setEditContent(event.target.value)}
                          maxLength={2000}
                          style={{ minHeight: 64 }}
                        />
                        <div className="ws-row">
                          <button type="button" className="ws-btn sm primary" onClick={() => void saveEdit(entry.id)}>
                            Save
                          </button>
                          <button type="button" className="ws-btn sm" onClick={() => setEditingId(null)}>
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : (
                      <p style={{ color: 'var(--ink)' }}>{entry.content}</p>
                    )}
                    <p className="meta">
                      Created {formatDate(entry.created_at)} · Updated {formatDate(entry.updated_at)} · Scope{' '}
                      {entry.scope === 'global' ? 'all chats' : 'this project only'} · Never training data
                    </p>
                  </div>
                  {editingId !== entry.id ? (
                    <div className="ws-row" style={{ gap: '0.25rem' }}>
                      <button
                        type="button"
                        className="ws-btn sm"
                        onClick={() => { setEditingId(entry.id); setEditContent(entry.content); }}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="ws-btn sm danger"
                        onClick={() => void removeEntry(entry)}
                        aria-label="Delete memory entry"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
