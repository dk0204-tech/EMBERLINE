'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Copy,
  FileText,
  History,
  Play,
  Plus,
  Save,
  Search,
  Square,
  Star,
  Trash2,
} from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { api, streamChat } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate, tagsFromInput } from '@/lib/phase11-format';
import type { PromptDetail, PromptVersion, SavedPrompt } from '@/lib/phase11';
import type { DocumentSummary, ModelInfo, ResponseLength, ResponseMode } from '@/lib/types';

function deriveVariables(body: string): string[] {
  const pattern = /\{\{\s*([a-zA-Z][a-zA-Z0-9_.-]{0,39})\s*\}\}/g;
  const found: string[] = [];
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(body)) !== null) {
    if (!found.includes(match[1])) found.push(match[1]);
  }
  return found;
}

const STARTER_BODY = `You are a precise research assistant.

Topic: {{topic}}
Audience: {{audience}}
Tone: {{tone}}
Output format: {{output_format}}

Write a structured brief that stays strictly within the supplied topic.`;

export function PromptStudio({ initialPromptId }: { initialPromptId?: string }) {
  const { token, ready } = useAuth();
  const [prompts, setPrompts] = useState<SavedPrompt[]>([]);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  const [favoritesOnly, setFavoritesOnly] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(initialPromptId || null);
  const [detail, setDetail] = useState<PromptDetail | null>(null);
  const [listLoading, setListLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [editor, setEditor] = useState({
    title: '',
    description: '',
    body: STARTER_BODY,
    category: 'general',
    tags: '',
    favorite: false,
  });
  const [isNew, setIsNew] = useState(false);
  const [saving, setSaving] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [rendered, setRendered] = useState<string | null>(null);
  const [renderMissing, setRenderMissing] = useState<string[]>([]);
  const [renderBusy, setRenderBusy] = useState(false);
  const [versions, setVersions] = useState<PromptVersion[]>([]);
  const [showVersions, setShowVersions] = useState(false);

  // Execution
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [modelId, setModelId] = useState('');
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedDocs, setSelectedDocs] = useState<string[]>([]);
  const [mode, setMode] = useState<ResponseMode>('balanced');
  const [length, setLength] = useState<ResponseLength>('standard');
  const [runBusy, setRunBusy] = useState(false);
  const [runOutput, setRunOutput] = useState('');
  const [runMeta, setRunMeta] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const applyDetail = useCallback((data: PromptDetail) => {
    setDetail(data);
    setVersions(data.versions || []);
    setEditor({
      title: data.title,
      description: data.description,
      body: data.body,
      category: data.category,
      tags: data.tags.join(', '),
      favorite: data.favorite,
    });
    setRendered(null);
    setRenderMissing([]);
    setValues({});
  }, []);

  const loadList = useCallback(async () => {
    if (!token) return;
    setListLoading(true);
    try {
      const data = await phase11Api.prompts(token, {
        q: query,
        category: category || undefined,
        favorite: favoritesOnly ? true : undefined,
        limit: 100,
        offset: 0,
      });
      setPrompts(data.prompts);
      setTotal(data.total);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setListLoading(false);
    }
  }, [token, query, category, favoritesOnly]);

  useEffect(() => {
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
      if (ready) setListLoading(false);
      return;
    }
    const handle = window.setTimeout(() => void loadList(), query ? 280 : 0);
    return () => window.clearTimeout(handle);
  }, [loadList, token, ready, query]);

  const loadDetail = useCallback(
    async (id: string) => {
      if (!token) return;
      try {
        const data = await phase11Api.prompt(id, token);
        applyDetail(data);
        setError(null);
      } catch (err) {
        setError(errorMessage(err));
      }
    },
    [token, applyDetail],
  );

  useEffect(() => {
    if (!token) return;
    if (selectedId) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- loads the selected prompt when the id changes
      void loadDetail(selectedId);
    } else if (!isNew) {
      setDetail(null);
    }
  }, [selectedId, token, loadDetail, isNew]);

  useEffect(() => {
    if (!token) return;
    api
      .models()
      .then((data) => {
        const hosted = data.models.filter((item) => item.execution_mode !== 'local');
        setModels(hosted);
        setModelId((current) => {
          if (current) return current;
          const preferred = data.default && hosted.some((item) => item.id === data.default) ? data.default : hosted[0]?.id;
          return preferred || '';
        });
      })
      .catch(() => undefined);
    api
      .documents(token)
      .then((data) => setDocuments(data.documents))
      .catch(() => undefined);
  }, [token]);

  const categories = useMemo(
    () => Array.from(new Set(prompts.map((item) => item.category))).sort(),
    [prompts],
  );
  const variables = useMemo(() => deriveVariables(editor.body), [editor.body]);
  const selectedModel = models.find((item) => item.id === modelId) || null;
  const supportsDocs = selectedModel?.document_context !== false;

  const startNew = () => {
    setIsNew(true);
    setSelectedId(null);
    setDetail(null);
    setVersions([]);
    setRendered(null);
    setRenderMissing([]);
    setValues({});
    setEditor({
      title: '',
      description: '',
      body: STARTER_BODY,
      category: 'general',
      tags: '',
      favorite: false,
    });
    setMessage(null);
    setError(null);
  };

  const selectPrompt = (id: string) => {
    setIsNew(false);
    setSelectedId(id);
    setMessage(null);
    setError(null);
  };

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || saving) return;
    if (!editor.title.trim() || !editor.body.trim()) {
      setError('A prompt needs a title and a body.');
      return;
    }
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const payload = {
        title: editor.title.trim(),
        description: editor.description.trim(),
        body: editor.body,
        category: editor.category.trim() || 'general',
        tags: tagsFromInput(editor.tags),
        favorite: editor.favorite,
      };
      if (isNew) {
        const created = await phase11Api.createPrompt(token, payload);
        setIsNew(false);
        setSelectedId(created.id);
        setMessage(`Saved “${created.title}” as version 1.`);
      } else if (selectedId) {
        await phase11Api.updatePrompt(selectedId, token, payload);
        setMessage('Prompt saved. Version history updates when the title or body changes.');
      }
      await loadList();
      if (!isNew && selectedId) {
        await loadDetail(selectedId);
      }
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const duplicate = async () => {
    if (!token || !selectedId) return;
    try {
      const copy = await phase11Api.duplicatePrompt(selectedId, token);
      setIsNew(false);
      setSelectedId(copy.id);
      setMessage(`Duplicated as “${copy.title}”.`);
      await loadList();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const remove = async () => {
    if (!token || !selectedId || !detail) return;
    if (!window.confirm(`Delete prompt “${detail.title}” and its version history? This cannot be undone.`)) {
      return;
    }
    try {
      await phase11Api.deletePrompt(selectedId, token);
      setSelectedId(null);
      setDetail(null);
      setIsNew(false);
      setMessage('Prompt deleted.');
      await loadList();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const toggleFavorite = async () => {
    if (!token || !selectedId || !detail) return;
    try {
      const updated = await phase11Api.updatePrompt(selectedId, token, { favorite: !detail.favorite });
      setDetail({ ...detail, ...updated, versions });
      setEditor((current) => ({ ...current, favorite: updated.favorite }));
      await loadList();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const preview = async () => {
    if (!token || !selectedId || isNew) {
      setError('Save the prompt before rendering a preview.');
      return;
    }
    setRenderBusy(true);
    setError(null);
    try {
      const result = await phase11Api.renderPrompt(selectedId, values, token);
      setRendered(result.rendered || '');
      const missing = Array.isArray(result.missing_variables) ? result.missing_variables : [];
      setRenderMissing(missing);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setRenderBusy(false);
    }
  };

  const restore = async (version: number) => {
    if (!token || !selectedId) return;
    try {
      await phase11Api.restorePromptVersion(selectedId, version, token);
      await loadDetail(selectedId);
      setMessage(`Restored version ${version} as a new version.`);
      await loadList();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const runPrompt = async () => {
    if (!token || runBusy) return;
    if (!selectedId || isNew) {
      setError('Save the prompt before running it.');
      return;
    }
    if (!modelId) {
      setError('No hosted model is available to run this prompt. Check provider configuration.');
      return;
    }
    setRunBusy(true);
    setRunError(null);
    setRunOutput('');
    setRunMeta(null);
    setError(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const result = await phase11Api.renderPrompt(selectedId, values, token);
      const renderedText = result.rendered || editor.body;
      const missing = Array.isArray(result.missing_variables) ? result.missing_variables : [];
      setRendered(renderedText);
      setRenderMissing(missing);
      if (missing.length > 0) {
        setRunError(`Missing variables: ${missing.join(', ')}. Fill them in before running.`);
        return;
      }
      const docsForRun = supportsDocs ? selectedDocs : [];
      if (!supportsDocs && selectedDocs.length > 0) {
        setRunMeta('Selected model does not support document context; documents were not sent.');
      }
      let ended = false;
      await streamChat(
        {
          messages: [{ role: 'user', content: renderedText }],
          model: modelId,
          requestId: `prompt-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          token,
          documentIds: docsForRun,
          allowFallback: false,
          responseMode: mode,
          responseLength: length,
          signal: controller.signal,
        },
        {
          onMeta: (meta) => {
            setRunMeta(`Selected model: ${selectedModel?.label || modelId} · answering with ${meta.model} (${meta.provider})`);
          },
          onDelta: (text) => setRunOutput((current) => current + text),
          onDone: (done) => {
            ended = true;
            if (done.model) {
              setRunMeta(`Selected model: ${selectedModel?.label || modelId} · answered with ${done.model}${done.provider ? ` (${done.provider})` : ''}`);
            }
          },
          onError: (err) => setRunError(err.message),
        },
      );
      if (!ended && !controller.signal.aborted) {
        setRunError('The prompt run ended before a complete answer was received.');
      }
    } catch (err) {
      setRunError(errorMessage(err));
    } finally {
      abortRef.current = null;
      setRunBusy(false);
    }
  };

  const stopRun = () => {
    abortRef.current?.abort();
    setRunBusy(false);
  };

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">Prompt Studio</span>
          <h1>Reusable prompts, versioned.</h1>
          <p>
            Build prompts with safe <code className="ws-mono">{'{{variables}}'}</code>, preview the rendered
            text, keep version history and run them through the existing Emberline runtime.
          </p>
        </div>
        <button type="button" className="ws-btn primary" onClick={startNew} disabled={!token}>
          <Plus size={14} /> New prompt
        </button>
      </div>

      {error ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{error}</div> : null}
      {message ? <div className="ws-ok" role="status" style={{ marginBottom: '1rem' }}>{message}</div> : null}

      <div className="ws-grid sidebar">
        <section className="ws-card" aria-label="Saved prompts">
          <div className="ws-form-stack">
            <div className="ws-search" style={{ width: '100%' }}>
              <Search size={14} aria-hidden="true" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search prompts"
                aria-label="Search saved prompts"
              />
            </div>
            <div className="ws-grid two" style={{ gap: '0.5rem' }}>
              <select
                className="ws-select"
                value={category}
                onChange={(event) => setCategory(event.target.value)}
                aria-label="Filter by category"
              >
                <option value="">All categories</option>
                {categories.map((item) => (
                  <option key={item} value={item}>{item}</option>
                ))}
              </select>
              <button
                type="button"
                className="ws-btn"
                onClick={() => setFavoritesOnly((value) => !value)}
                aria-pressed={favoritesOnly}
              >
                <Star size={13} /> {favoritesOnly ? 'Favorites only' : 'All prompts'}
              </button>
            </div>
          </div>

          <p className="ws-faint" style={{ marginTop: '0.7rem' }}>
            {total} saved prompt{total === 1 ? '' : 's'}
          </p>

          {listLoading ? (
            <p className="ws-muted" style={{ marginTop: '0.8rem' }}>Loading prompts…</p>
          ) : prompts.length === 0 ? (
            <div className="ws-empty" style={{ marginTop: '0.8rem' }}>
              <FileText size={20} style={{ margin: '0 auto 0.5rem', color: 'var(--copper)' }} />
              <h3>{query || category || favoritesOnly ? 'No prompts match' : 'No saved prompts'}</h3>
              <p>Create a prompt with variables, or adjust the search filters.</p>
              <button type="button" className="ws-btn sm primary" onClick={startNew}>
                <Plus size={12} /> New prompt
              </button>
            </div>
          ) : (
            <div className="ws-list" style={{ marginTop: '0.5rem' }}>
              {prompts.map((prompt) => (
                <button
                  key={prompt.id}
                  type="button"
                  className="ws-list-row"
                  style={{
                    width: '100%',
                    textAlign: 'left',
                    background: selectedId === prompt.id ? 'rgba(224,74,50,0.08)' : 'transparent',
                    borderRadius: 8,
                    padding: '0.65rem 0.5rem',
                  }}
                  onClick={() => selectPrompt(prompt.id)}
                  aria-current={selectedId === prompt.id ? 'true' : undefined}
                >
                  <div className="grow">
                    <strong>
                      {prompt.favorite ? '★ ' : ''}
                      {prompt.title}
                    </strong>
                    <p>{prompt.description || 'No description'}</p>
                    <p className="meta">
                      {prompt.category} · v{prompt.current_version} · {prompt.variables.length} variable
                      {prompt.variables.length === 1 ? '' : 's'}
                    </p>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="ws-card" aria-label="Prompt editor">
          {!isNew && !detail ? (
            <div className="ws-empty" style={{ border: 0 }}>
              <h3>Select a prompt or create a new one</h3>
              <p>Saved prompts show their editor, variables, preview, version history and run controls here.</p>
              <button type="button" className="ws-btn primary" onClick={startNew}>
                <Plus size={13} /> New prompt
              </button>
            </div>
          ) : (
            <>
              <div className="ws-card-head">
                <h2>{isNew ? 'New prompt' : `Editing: ${detail?.title || editor.title}`}</h2>
                {detail ? (
                  <div className="ws-row">
                    <span className="ws-badge">v{detail.current_version}</span>
                    <button type="button" className="ws-btn sm" onClick={() => void toggleFavorite()}>
                      <Star size={12} /> {detail.favorite ? 'Favorited' : 'Favorite'}
                    </button>
                    <button type="button" className="ws-btn sm" onClick={() => void duplicate()}>
                      <Copy size={12} /> Duplicate
                    </button>
                    <button type="button" className="ws-btn sm danger" onClick={() => void remove()}>
                      <Trash2 size={12} /> Delete
                    </button>
                  </div>
                ) : null}
              </div>

              <form className="ws-form-stack" onSubmit={save}>
                <div className="ws-grid two" style={{ gap: '0.75rem' }}>
                  <div className="ws-field">
                    <label htmlFor="prompt-title">Title</label>
                    <input
                      id="prompt-title"
                      className="ws-input"
                      value={editor.title}
                      onChange={(event) => setEditor({ ...editor, title: event.target.value })}
                      maxLength={160}
                      required
                    />
                  </div>
                  <div className="ws-field">
                    <label htmlFor="prompt-category">Category</label>
                    <input
                      id="prompt-category"
                      className="ws-input"
                      value={editor.category}
                      onChange={(event) => setEditor({ ...editor, category: event.target.value })}
                      maxLength={80}
                      placeholder="general"
                      list="prompt-categories"
                    />
                    <datalist id="prompt-categories">
                      {categories.map((item) => (
                        <option key={item} value={item} />
                      ))}
                    </datalist>
                  </div>
                </div>
                <div className="ws-grid two" style={{ gap: '0.75rem' }}>
                  <div className="ws-field">
                    <label htmlFor="prompt-tags">Tags (comma separated)</label>
                    <input
                      id="prompt-tags"
                      className="ws-input"
                      value={editor.tags}
                      onChange={(event) => setEditor({ ...editor, tags: event.target.value })}
                      placeholder="research, brief"
                    />
                  </div>
                  <div className="ws-field">
                    <label htmlFor="prompt-description">Description</label>
                    <input
                      id="prompt-description"
                      className="ws-input"
                      value={editor.description}
                      onChange={(event) => setEditor({ ...editor, description: event.target.value })}
                      maxLength={2000}
                    />
                  </div>
                </div>
                <div className="ws-field">
                  <label htmlFor="prompt-body">Prompt body</label>
                  <textarea
                    id="prompt-body"
                    className="ws-textarea"
                    value={editor.body}
                    onChange={(event) => setEditor({ ...editor, body: event.target.value })}
                    rows={9}
                    maxLength={20000}
                    style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.78rem' }}
                    required
                  />
                  <span className="hint">
                    Variables use <code>{'{{name}}'}</code>. They are replaced as plain text only; no
                    expressions or code are executed.
                  </span>
                </div>
                <div className="ws-row between">
                  <div className="ws-row" style={{ gap: '0.35rem' }}>
                    {variables.length === 0 ? (
                      <span className="ws-faint">No variables detected</span>
                    ) : (
                      variables.map((name) => (
                        <span key={name} className="ws-badge hot">{`{{${name}}}`}</span>
                      ))
                    )}
                  </div>
                  <button type="submit" className="ws-btn primary" disabled={saving}>
                    <Save size={13} /> {saving ? 'Saving…' : 'Save prompt'}
                  </button>
                </div>
              </form>

              {detail ? (
                <>
                  <div className="ws-card-head" style={{ marginTop: '1.4rem' }}>
                    <h2>Variables and preview</h2>
                    <button type="button" className="ws-btn sm" onClick={() => setShowVersions((value) => !value)}>
                      <History size={12} /> {showVersions ? 'Hide versions' : `Version history (${versions.length})`}
                    </button>
                  </div>

                  {showVersions ? (
                    <div className="ws-list" style={{ marginBottom: '1rem' }}>
                      {versions.map((version) => (
                        <div key={version.version} className="ws-list-row">
                          <div className="grow">
                            <strong>v{version.version} · {version.title}</strong>
                            <p className="ws-mono" style={{ color: 'var(--muted)' }}>{version.body.slice(0, 180)}</p>
                            <p className="meta">{formatDate(version.created_at)}</p>
                          </div>
                          <button type="button" className="ws-btn sm" onClick={() => void restore(version.version)}>
                            Restore
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  {variables.length === 0 ? (
                    <p className="ws-muted">This prompt has no variables. Preview renders the body unchanged.</p>
                  ) : (
                    <div className="ws-grid two" style={{ gap: '0.7rem' }}>
                      {variables.map((name) => (
                        <div key={name} className="ws-field">
                          <label htmlFor={`var-${name}`}>{`{{${name}}}`}</label>
                          <input
                            id={`var-${name}`}
                            className="ws-input"
                            value={values[name] || ''}
                            onChange={(event) => setValues({ ...values, [name]: event.target.value.slice(0, 4000) })}
                            placeholder={`Value for ${name}`}
                          />
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="ws-row" style={{ marginTop: '0.7rem' }}>
                    <button type="button" className="ws-btn" onClick={() => void preview()} disabled={renderBusy}>
                      {renderBusy ? 'Rendering…' : 'Preview rendered prompt'}
                    </button>
                    {renderMissing.length > 0 ? (
                      <span className="ws-faint">Missing: {renderMissing.join(', ')}</span>
                    ) : null}
                  </div>
                  {rendered !== null ? (
                    <div className="ws-output" style={{ marginTop: '0.7rem' }}>
                      {rendered || '(empty)'}
                    </div>
                  ) : null}

                  <div className="ws-card-head" style={{ marginTop: '1.5rem' }}>
                    <h2>Run prompt</h2>
                    <span className="ws-badge">Existing runtime</span>
                  </div>
                  <div className="ws-grid two" style={{ gap: '0.7rem' }}>
                    <div className="ws-field">
                      <label htmlFor="prompt-model">Model</label>
                      <select
                        id="prompt-model"
                        className="ws-select"
                        value={modelId}
                        onChange={(event) => {
                          setModelId(event.target.value);
                          setRunOutput('');
                          setRunMeta(null);
                          setRunError(null);
                        }}
                      >
                        {models.length === 0 ? <option value="">No hosted models available</option> : null}
                        {models.length > 0 && !modelId ? <option value="">Select a model</option> : null}
                        {models.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.label}{item.identity ? ` · ${item.identity}` : ''}
                          </option>
                        ))}
                      </select>
                      <span className="hint">
                        Selected: <strong>{selectedModel ? `${selectedModel.label} (${selectedModel.provider})` : modelId || 'none'}</strong>.
                        Never substituted silently.
                      </span>
                    </div>
                    <div className="ws-grid two" style={{ gap: '0.5rem' }}>
                      <div className="ws-field">
                        <label htmlFor="prompt-mode">Response mode</label>
                        <select
                          id="prompt-mode"
                          className="ws-select"
                          value={mode}
                          onChange={(event) => setMode(event.target.value as ResponseMode)}
                        >
                          <option value="fast">Fast</option>
                          <option value="balanced">Balanced</option>
                          <option value="deep">Deep</option>
                        </select>
                      </div>
                      <div className="ws-field">
                        <label htmlFor="prompt-length">Length</label>
                        <select
                          id="prompt-length"
                          className="ws-select"
                          value={length}
                          onChange={(event) => setLength(event.target.value as ResponseLength)}
                        >
                          <option value="concise">Concise</option>
                          <option value="standard">Standard</option>
                          <option value="detailed">Detailed</option>
                        </select>
                      </div>
                    </div>
                  </div>

                  <div className="ws-field" style={{ marginTop: '0.8rem' }}>
                    <label>Document context (owned documents, optional)</label>
                    {documents.length === 0 ? (
                      <span className="hint">No owned documents available. Upload documents in Knowledge Library.</span>
                    ) : (
                      <div className="ws-row" style={{ gap: '0.4rem' }}>
                        {documents.map((doc) => {
                          const activeDoc = selectedDocs.includes(doc.id);
                          return (
                            <button
                              key={doc.id}
                              type="button"
                              className="ws-btn sm"
                              aria-pressed={activeDoc}
                              style={activeDoc ? { borderColor: 'rgba(224,74,50,0.55)', color: '#ffb09c' } : undefined}
                              onClick={() =>
                                setSelectedDocs((current) =>
                                  activeDoc ? current.filter((id) => id !== doc.id) : [...current, doc.id].slice(0, 10),
                                )
                              }
                            >
                              {doc.filename}
                            </button>
                          );
                        })}
                      </div>
                    )}
                    {!supportsDocs && selectedDocs.length > 0 ? (
                      <span className="hint" style={{ color: '#f0b4a6' }}>
                        {selectedModel?.label || modelId} does not declare document context support; selected
                        documents will not be sent.
                      </span>
                    ) : null}
                  </div>

                  {runError ? <div className="ws-error" role="alert" style={{ marginTop: '0.8rem' }}>{runError}</div> : null}
                  {runMeta ? <div className="ws-note" style={{ marginTop: '0.8rem' }}>{runMeta}</div> : null}

                  <div className="ws-row" style={{ marginTop: '0.9rem' }}>
                    <button
                      type="button"
                      className="ws-btn primary"
                      onClick={() => void runPrompt()}
                      disabled={runBusy || !modelId}
                    >
                      <Play size={13} /> {runBusy ? 'Running…' : 'Run prompt'}
                    </button>
                    {runBusy ? (
                      <button type="button" className="ws-btn danger" onClick={stopRun}>
                        <Square size={12} /> Stop
                      </button>
                    ) : null}
                  </div>

                  {runOutput || runBusy ? (
                    <div className="ws-output" style={{ marginTop: '0.8rem', minHeight: '4rem' }} aria-live="polite">
                      {runOutput || 'Waiting for the selected model…'}
                    </div>
                  ) : null}
                </>
              ) : (
                <p className="ws-faint" style={{ marginTop: '0.8rem' }}>
                  Save this prompt to enable variable preview, version history and execution.
                </p>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
