'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { Archive, ArchiveRestore, FolderKanban, Pencil, Plus, Trash2 } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate } from '@/lib/phase11-format';
import type { ProjectSummary } from '@/lib/phase11';
import type { ModelInfo } from '@/lib/types';

const ICONS = ['folder', 'flask', 'code', 'book', 'briefcase', 'sparkles'];

interface ProjectDraft {
  name: string;
  description: string;
  icon: string;
  instructions: string;
  preferred_model: string;
}

const EMPTY_DRAFT: ProjectDraft = {
  name: '',
  description: '',
  icon: 'folder',
  instructions: '',
  preferred_model: '',
};

export function ProjectsWorkspace() {
  const { token, ready } = useAuth();
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [archived, setArchived] = useState(false);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editorOpen, setEditorOpen] = useState(false);
  const [editing, setEditing] = useState<ProjectSummary | null>(null);
  const [draft, setDraft] = useState<ProjectDraft>(EMPTY_DRAFT);
  const [details, setDetails] = useState<{ instructions: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ProjectSummary | null>(null);
  const [deleting, setDeleting] = useState(false);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const data = await phase11Api.projects(token, archived);
      setProjects(data.projects);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [token, archived]);

  useEffect(() => {
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
      if (ready) setLoading(false);
      return;
    }
    void load();
  }, [load, token, ready]);

  useEffect(() => {
    api
      .models()
      .then((data) => setModels(data.models.filter((item) => item.execution_mode !== 'local')))
      .catch(() => undefined);
  }, []);

  const openCreate = () => {
    setEditing(null);
    setDraft(EMPTY_DRAFT);
    setDetails(null);
    setFormError(null);
    setEditorOpen(true);
  };

  const openEdit = async (project: ProjectSummary) => {
    if (!token) return;
    setEditing(project);
    setDraft({
      name: project.name,
      description: project.description,
      icon: project.icon || 'folder',
      instructions: '',
      preferred_model: project.preferred_model || '',
    });
    setFormError(null);
    setEditorOpen(true);
    try {
      const detail = await phase11Api.project(project.id, token);
      setDraft((current) => ({ ...current, instructions: detail.instructions || '' }));
      setDetails({ instructions: detail.instructions || '' });
    } catch {
      setDetails(null);
    }
  };

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || saving) return;
    if (!draft.name.trim()) {
      setFormError('Give the project a name.');
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      const payload = {
        name: draft.name.trim(),
        description: draft.description.trim(),
        icon: draft.icon,
        instructions: draft.instructions.trim(),
        preferred_model: draft.preferred_model || null,
      };
      if (editing) {
        await phase11Api.updateProject(editing.id, token, payload);
      } else {
        await phase11Api.createProject(token, payload);
      }
      setEditorOpen(false);
      setEditing(null);
      await load();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const toggleArchive = async (project: ProjectSummary) => {
    if (!token) return;
    try {
      await phase11Api.updateProject(project.id, token, { archived: !project.archived });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const deleteProject = async () => {
    if (!token || !deleteTarget || deleting) return;
    setDeleting(true);
    try {
      await phase11Api.deleteProject(deleteTarget.id, token);
      setDeleteTarget(null);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">Projects</span>
          <h1>Project workspaces</h1>
          <p>
            Each project keeps its own instructions, preferred model, owned documents and
            conversations. Context never leaks into other projects.
          </p>
        </div>
        <div className="ws-row">
          <button
            type="button"
            className="ws-btn"
            onClick={() => setArchived((value) => !value)}
          >
            <Archive size={13} /> {archived ? 'View active projects' : 'View archived projects'}
          </button>
          <button type="button" className="ws-btn primary" onClick={openCreate} disabled={!token}>
            <Plus size={14} /> New project
          </button>
        </div>
      </div>

      {error ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{error}</div> : null}

      {loading ? (
        <div className="ws-card" aria-busy="true"><p className="ws-muted">Loading projects…</p></div>
      ) : projects.length === 0 ? (
        <div className="ws-card">
          <div className="ws-empty" style={{ border: 0 }}>
            <FolderKanban size={22} style={{ margin: '0 auto 0.6rem', color: 'var(--copper)' }} />
            <h3>{archived ? 'No archived projects' : 'No projects yet'}</h3>
            <p>
              {archived
                ? 'Projects you archive will be kept here and can be restored at any time.'
                : 'Create a project for a research topic, client, codebase or writing effort.'}
            </p>
            {!archived ? (
              <button type="button" className="ws-btn primary" onClick={openCreate}>
                <Plus size={14} /> Create your first project
              </button>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="ws-grid three">
          {projects.map((project) => (
            <article key={project.id} className="ws-card">
              <div className="ws-card-head">
                <span className="ws-badge">{project.icon || 'folder'}</span>
                {project.archived ? <span className="ws-badge warn">Archived</span> : null}
              </div>
              <h2 style={{ marginTop: 0 }}>
                <Link href={`/projects/${project.id}`} style={{ textDecoration: 'none', color: 'inherit' }}>
                  {project.name}
                </Link>
              </h2>
              <p className="ws-muted" style={{ marginTop: '0.4rem', minHeight: '2.4em' }}>
                {project.description || 'No description yet.'}
              </p>
              <div className="ws-row" style={{ marginTop: '0.8rem', gap: '0.4rem' }}>
                <span className="ws-badge">{project.conversation_count} conversations</span>
                <span className="ws-badge">{project.document_count} documents</span>
              </div>
              <p className="ws-faint" style={{ marginTop: '0.65rem' }}>
                {project.preferred_model ? `Preferred: ${project.preferred_model}` : 'No preferred model'} ·{' '}
                Updated {formatDate(project.updated_at)}
              </p>
              <div className="ws-row" style={{ marginTop: '0.9rem' }}>
                <Link href={`/projects/${project.id}`} className="ws-btn sm primary" style={{ textDecoration: 'none' }}>
                  Open
                </Link>
                <button type="button" className="ws-btn sm" onClick={() => void openEdit(project)}>
                  <Pencil size={12} /> Edit
                </button>
                <button type="button" className="ws-btn sm" onClick={() => void toggleArchive(project)}>
                  {project.archived ? <ArchiveRestore size={12} /> : <Archive size={12} />}
                  {project.archived ? 'Restore' : 'Archive'}
                </button>
                <button type="button" className="ws-btn sm danger" onClick={() => setDeleteTarget(project)}>
                  <Trash2 size={12} /> Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      {editorOpen ? (
        <div className="ws-modal-backdrop" role="presentation" onClick={() => !saving && setEditorOpen(false)}>
          <div className="ws-modal" role="dialog" aria-modal="true" aria-labelledby="project-editor-title" onClick={(event) => event.stopPropagation()}>
            <div className="ws-modal-head">
              <div>
                <h2 id="project-editor-title">{editing ? 'Edit project' : 'New project'}</h2>
                <p>Project instructions are used only for conversations active inside this project.</p>
              </div>
            </div>
            <form className="ws-form-stack" onSubmit={save}>
              <div className="ws-field">
                <label htmlFor="project-name">Name</label>
                <input
                  id="project-name"
                  className="ws-input"
                  value={draft.name}
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                  maxLength={120}
                  required
                  autoFocus
                />
              </div>
              <div className="ws-field">
                <label htmlFor="project-description">Description</label>
                <textarea
                  id="project-description"
                  className="ws-textarea"
                  value={draft.description}
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                  maxLength={2000}
                  style={{ minHeight: 64 }}
                />
              </div>
              <div className="ws-grid two" style={{ gap: '0.75rem' }}>
                <div className="ws-field">
                  <label htmlFor="project-icon">Icon</label>
                  <select
                    id="project-icon"
                    className="ws-select"
                    value={draft.icon}
                    onChange={(event) => setDraft({ ...draft, icon: event.target.value })}
                  >
                    {ICONS.map((icon) => (
                      <option key={icon} value={icon}>{icon}</option>
                    ))}
                  </select>
                </div>
                <div className="ws-field">
                  <label htmlFor="project-model">Preferred model</label>
                  <select
                    id="project-model"
                    className="ws-select"
                    value={draft.preferred_model}
                    onChange={(event) => setDraft({ ...draft, preferred_model: event.target.value })}
                  >
                    <option value="">No preferred model</option>
                    {draft.preferred_model && !models.some((item) => item.id === draft.preferred_model) ? (
                      <option value={draft.preferred_model}>{draft.preferred_model} (current)</option>
                    ) : null}
                    {models.map((item) => (
                      <option key={item.id} value={item.id}>{item.label}{item.identity ? ` · ${item.identity}` : ''}</option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="ws-field">
                <label htmlFor="project-instructions">Project instructions</label>
                <textarea
                  id="project-instructions"
                  className="ws-textarea"
                  value={draft.instructions}
                  onChange={(event) => setDraft({ ...draft, instructions: event.target.value })}
                  maxLength={4000}
                  placeholder="e.g. Answer in the style of this team's research notes. Always cite project documents."
                />
                <span className="hint">
                  {details ? 'Loaded from your saved project.' : editing ? 'Loading instructions…' : 'Optional. Used only while this project is active.'}
                </span>
              </div>
              {formError ? <div className="ws-error" role="alert">{formError}</div> : null}
              <div className="ws-row between">
                <span />
                <div className="ws-row">
                  <button type="button" className="ws-btn" onClick={() => setEditorOpen(false)} disabled={saving}>
                    Cancel
                  </button>
                  <button type="submit" className="ws-btn primary" disabled={saving}>
                    {saving ? 'Saving…' : editing ? 'Save changes' : 'Create project'}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {deleteTarget ? (
        <div className="ws-modal-backdrop" role="presentation" onClick={() => !deleting && setDeleteTarget(null)}>
          <div className="ws-modal" role="dialog" aria-modal="true" aria-labelledby="project-delete-title" onClick={(event) => event.stopPropagation()}>
            <div className="ws-modal-head">
              <div>
                <h2 id="project-delete-title">Delete “{deleteTarget.name}”?</h2>
                <p>
                  The project, its document links and its project-scoped memory notes are removed.
                  Conversations, documents and global memory stay in your account.
                </p>
              </div>
            </div>
            <div className="ws-row between">
              <span />
              <div className="ws-row">
                <button type="button" className="ws-btn" onClick={() => setDeleteTarget(null)} disabled={deleting}>
                  Cancel
                </button>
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
