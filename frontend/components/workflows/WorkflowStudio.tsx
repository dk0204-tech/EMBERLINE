'use client';

import { useCallback, useEffect, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Play,
  Plus,
  RotateCcw,
  Save,
  Square,
  Trash2,
  Workflow as WorkflowIcon,
} from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDateTime } from '@/lib/phase11-format';
import type { Workflow, WorkflowRun, WorkflowStep } from '@/lib/phase11';
import type { ModelInfo } from '@/lib/types';

const MAX_STEPS = 8;

const TEMPLATES: { label: string; name: string; description: string; steps: WorkflowStep[] }[] = [
  {
    label: 'Research summary',
    name: 'Research summary',
    description: 'Analyse supplied content, produce structured findings and a final summary.',
    steps: [
      { title: 'Analyse', instruction: 'Analyse the provided material carefully. List key claims and gaps.', model: null, input_from: null },
      { title: 'Structured findings', instruction: 'Turn the analysis into clear, structured findings grouped by theme.', model: null, input_from: 0 },
      { title: 'Final summary', instruction: 'Write a concise final summary for a busy reader using only the findings above.', model: null, input_from: 1 },
    ],
  },
  {
    label: 'Document Q&A',
    name: 'Document analysis',
    description: 'Break down supplied excerpts and produce a combined answer.',
    steps: [
      { title: 'Extract', instruction: 'Extract the passages relevant to the question from the supplied material.', model: null, input_from: null },
      { title: 'Analyse', instruction: 'Analyse the extracted passages. Note conflicts and uncertainties.', model: null, input_from: 0 },
      { title: 'Cited answer', instruction: 'Give a final answer based on the analysis. State clearly when the material does not answer the question.', model: null, input_from: 1 },
    ],
  },
  {
    label: 'Code review',
    name: 'Coding workflow',
    description: 'Explain, analyse, identify issues, propose a fix and review it.',
    steps: [
      { title: 'Explain task', instruction: 'Restate the task and the supplied code in plain language.', model: null, input_from: null },
      { title: 'Identify issues', instruction: 'Identify correctness, security and clarity issues in the code or task above.', model: null, input_from: 0 },
      { title: 'Proposed solution', instruction: 'Propose a concrete solution with code and brief reasoning.', model: null, input_from: 1 },
      { title: 'Review solution', instruction: 'Review the proposed solution for mistakes, trade-offs and missing tests.', model: null, input_from: 2 },
    ],
  },
];

function blankStep(model: string | null = null): WorkflowStep {
  return { title: '', instruction: '', model, input_from: null };
}

export function WorkflowStudio() {
  const { token, ready } = useAuth();
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [steps, setSteps] = useState<WorkflowStep[]>([blankStep()]);
  const [isNew, setIsNew] = useState(true);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [runInput, setRunInput] = useState('');
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const [runBusy, setRunBusy] = useState(false);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);

  const loadList = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const data = await phase11Api.workflows(token);
      setWorkflows(data.workflows);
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
    void loadList();
    api
      .models()
      .then((data) => setModels(data.models.filter((item) => item.execution_mode !== 'local')))
      .catch(() => undefined);
  }, [loadList, token, ready]);

  const applyWorkflow = (workflow: Workflow) => {
    setSelectedId(workflow.id);
    setName(workflow.name);
    setDescription(workflow.description || '');
    setSteps(
      workflow.steps.length > 0
        ? workflow.steps.map((step) => ({
            title: step.title,
            instruction: step.instruction,
            model: step.model || null,
            input_from: step.input_from ?? null,
          }))
        : [blankStep()],
    );
    setIsNew(false);
    setRun(null);
  };

  const startNew = (templateIndex?: number) => {
    const template = templateIndex !== undefined ? TEMPLATES[templateIndex] : null;
    setSelectedId(null);
    setIsNew(true);
    setName(template?.name || '');
    setDescription(template?.description || '');
    const defaultModel = models[0]?.id ?? null;
    setSteps(
      template
        ? template.steps.map((step) => ({ ...step, model: step.model ?? defaultModel }))
        : [blankStep(defaultModel)],
    );
    setRun(null);
    setRuns([]);
    setError(null);
    setMessage(null);
  };

  const selectWorkflow = async (id: string) => {
    if (!token) return;
    setError(null);
    setMessage(null);
    try {
      const workflow = await phase11Api.workflow(id, token);
      applyWorkflow(workflow);
      const history = await phase11Api.workflowRuns(id, token).catch(() => ({ runs: [] }));
      setRuns(history.runs.slice(0, 8));
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const updateStep = (index: number, patch: Partial<WorkflowStep>) => {
    setSteps((current) => current.map((step, i) => (i === index ? { ...step, ...patch } : step)));
  };

  const moveStep = (index: number, direction: -1 | 1) => {
    const target = index + direction;
    if (target < 0 || target >= steps.length) return;
    setSteps((current) => {
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      // Remap input_from references so the visible order stays valid.
      const oldToNew = new Map<number, number>();
      current.forEach((_, oldIndex) => {
        if (oldIndex === index) oldToNew.set(oldIndex, target);
        else if (oldIndex === target) oldToNew.set(oldIndex, index);
        else oldToNew.set(oldIndex, oldIndex);
      });
      return next.map((step) => {
        if (step.input_from === null || step.input_from === undefined) return step;
        const sourceIndex = oldToNew.get(step.input_from);
        return { ...step, input_from: sourceIndex ?? null };
      });
    });
  };

  const validateLocal = (): string | null => {
    if (!name.trim()) return 'Give the workflow a name.';
    if (steps.length === 0) return 'Add at least one step.';
    if (steps.length > MAX_STEPS) return `A workflow can have at most ${MAX_STEPS} steps.`;
    for (let i = 0; i < steps.length; i += 1) {
      if (!steps[i].title.trim()) return `Step ${i + 1} needs a title.`;
      if (!steps[i].instruction.trim()) return `Step ${i + 1} needs an instruction.`;
      if (!steps[i].model) return `Choose a model for step ${i + 1}. Server-default execution is not allowed.`;
      const from = steps[i].input_from;
      if (from !== null && from !== undefined && (from < 0 || from >= i)) {
        return `Step ${i + 1} can only take input from an earlier step.`;
      }
    }
    return null;
  };

  const save = async () => {
    if (!token || saving) return;
    const problem = validateLocal();
    if (problem) {
      setError(problem);
      return;
    }
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const payload = {
        name: name.trim(),
        description: description.trim(),
        steps: steps.map((step, index) => ({
          title: step.title.trim(),
          instruction: step.instruction.trim(),
          model: step.model || null,
          input_from: index === 0 ? null : step.input_from ?? null,
        })),
      };
      const saved = isNew
        ? await phase11Api.createWorkflow(token, payload)
        : await phase11Api.updateWorkflow(selectedId as string, token, payload);
      applyWorkflow(saved);
      setMessage('Workflow saved. Nothing runs until you press Start run.');
      await loadList();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!token || !selectedId || isNew) return;
    if (!window.confirm('Delete this workflow and its recorded runs? This cannot be undone.')) return;
    try {
      await phase11Api.deleteWorkflow(selectedId, token);
      startNew();
      setMessage('Workflow deleted.');
      await loadList();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const activeRunId = run && ['queued', 'running'].includes(run.status) ? run.id : null;

  useEffect(() => {
    if (!token || !activeRunId) return;
    let cancelled = false;
    const poll = window.setInterval(() => {
      phase11Api
        .workflowRun(activeRunId, token)
        .then((updated) => {
          if (cancelled) return;
          setRun(updated);
          if (!['queued', 'running'].includes(updated.status)) {
            window.clearInterval(poll);
            setRunBusy(false);
            setRuns((current) => [updated, ...current.filter((item) => item.id !== updated.id)].slice(0, 8));
          }
        })
        .catch(() => undefined);
    }, 1300);
    return () => {
      cancelled = true;
      window.clearInterval(poll);
    };
  }, [activeRunId, token]);

  const startRun = async () => {
    if (!token || !selectedId || isNew || runBusy) return;
    if (!runInput.trim()) {
      setError('Provide input for the workflow before starting.');
      return;
    }
    setRunBusy(true);
    setError(null);
    setMessage(null);
    setRun(null);
    try {
      const created = await phase11Api.startWorkflowRun(selectedId, token, runInput.trim());
      setRun(created);
    } catch (err) {
      setError(errorMessage(err));
      setRunBusy(false);
    }
  };

  const cancelRun = async () => {
    if (!token || !run || !['queued', 'running'].includes(run.status)) return;
    try {
      const updated = await phase11Api.cancelWorkflowRun(run.id, token);
      setRun(updated);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const retryRun = async () => {
    if (!token || !run || ['queued', 'running', 'completed'].includes(run.status) || runBusy) return;
    setRunBusy(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await phase11Api.retryWorkflowRun(run.id, token);
      setRun(updated);
      setRuns((current) => [updated, ...current.filter((item) => item.id !== updated.id)].slice(0, 8));
    } catch (err) {
      setError(errorMessage(err));
      setRunBusy(false);
    }
  };

  const deleteRun = async () => {
    if (!token || !run || ['queued', 'running'].includes(run.status)) return;
    if (!window.confirm('Delete this recorded run and its inputs and step outputs? This cannot be undone.')) return;
    setError(null);
    try {
      await phase11Api.deleteWorkflowRun(run.id, token);
      setRuns((current) => current.filter((item) => item.id !== run.id));
      setRun(null);
      setRunBusy(false);
      setMessage('Run deleted.');
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const selectedModelLabel = (modelId: string | null | undefined) => {
    if (!modelId) return 'Choose a model';
    const found = models.find((item) => item.id === modelId);
    return found ? `${found.label}${found.identity ? ` · ${found.identity}` : ''}` : modelId;
  };

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">Workflow Studio</span>
          <h1>Controlled, visible AI steps.</h1>
          <p>
            Compose up to {MAX_STEPS} sequential steps with per-step model choice and explicit input
            mapping. Runs start only when you press Start run, show real status, and can be cancelled.
            No autonomous loops, shell commands, web browsing or paid tools are executed.
          </p>
        </div>
        <div className="ws-row">
          {TEMPLATES.map((template, index) => (
            <button
              key={template.label}
              type="button"
              className="ws-btn"
              onClick={() => startNew(index)}
              disabled={!token}
            >
              <Plus size={13} /> {template.label}
            </button>
          ))}
          <button type="button" className="ws-btn primary" onClick={() => startNew()} disabled={!token}>
            <Plus size={14} /> New workflow
          </button>
        </div>
      </div>

      {error ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{error}</div> : null}
      {message ? <div className="ws-ok" role="status" style={{ marginBottom: '1rem' }}>{message}</div> : null}

      <div className="ws-grid sidebar">
        <section className="ws-card" aria-label="Saved workflows">
          <div className="ws-card-head">
            <h2>Saved workflows</h2>
            <span className="ws-badge">{workflows.length}</span>
          </div>
          {loading ? (
            <p className="ws-muted">Loading workflows…</p>
          ) : workflows.length === 0 ? (
            <div className="ws-empty">
              <WorkflowIcon size={20} style={{ margin: '0 auto 0.5rem', color: 'var(--copper)' }} />
              <h3>No workflows yet</h3>
              <p>Start from a template or build a step list from scratch.</p>
            </div>
          ) : (
            <div className="ws-list">
              {workflows.map((workflow) => (
                <button
                  key={workflow.id}
                  type="button"
                  className="ws-list-row"
                  style={{
                    width: '100%',
                    textAlign: 'left',
                    background: selectedId === workflow.id ? 'rgba(224,74,50,0.08)' : 'transparent',
                    borderRadius: 8,
                    padding: '0.65rem 0.5rem',
                  }}
                  onClick={() => void selectWorkflow(workflow.id)}
                  aria-current={selectedId === workflow.id ? 'true' : undefined}
                >
                  <div className="grow">
                    <strong>{workflow.name}</strong>
                    <p>{workflow.description || 'No description'}</p>
                    <p className="meta">
                      {workflow.steps.length} step{workflow.steps.length === 1 ? '' : 's'} · updated{' '}
                      {formatDateTime(workflow.updated_at)}
                    </p>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        <div className="ws-grid" style={{ gap: '1rem' }}>
          <section className="ws-card">
            <div className="ws-card-head">
              <h2>{isNew ? 'New workflow' : 'Workflow builder'}</h2>
              <div className="ws-row">
                <button type="button" className="ws-btn primary" onClick={() => void save()} disabled={saving || !token}>
                  <Save size={13} /> {saving ? 'Saving…' : 'Save workflow'}
                </button>
                {!isNew ? (
                  <button type="button" className="ws-btn danger" onClick={() => void remove()}>
                    <Trash2 size={13} /> Delete
                  </button>
                ) : null}
              </div>
            </div>

            <div className="ws-grid two" style={{ gap: '0.75rem' }}>
              <div className="ws-field">
                <label htmlFor="workflow-name">Name</label>
                <input
                  id="workflow-name"
                  className="ws-input"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  maxLength={160}
                  placeholder="e.g. Research summary"
                />
              </div>
              <div className="ws-field">
                <label htmlFor="workflow-description">Description</label>
                <input
                  id="workflow-description"
                  className="ws-input"
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  maxLength={2000}
                />
              </div>
            </div>

            <div className="ws-card-head" style={{ marginTop: '1.2rem' }}>
              <h3>Steps ({steps.length}/{MAX_STEPS})</h3>
              <button
                type="button"
                className="ws-btn sm"
                onClick={() => setSteps((current) => [...current, blankStep(models[0]?.id ?? null)])}
                disabled={steps.length >= MAX_STEPS}
              >
                <Plus size={12} /> Add step
              </button>
            </div>

            {steps.map((step, index) => (
              <div key={index} className="ws-card" style={{ marginBottom: '0.7rem', padding: '0.9rem' }}>
                <div className="ws-row between" style={{ marginBottom: '0.6rem' }}>
                  <span className="ws-badge hot">Step {index + 1}</span>
                  <div className="ws-row" style={{ gap: '0.2rem' }}>
                    <button
                      type="button"
                      className="ws-btn sm icon"
                      onClick={() => moveStep(index, -1)}
                      disabled={index === 0}
                      aria-label={`Move step ${index + 1} up`}
                    >
                      <ArrowUp size={12} />
                    </button>
                    <button
                      type="button"
                      className="ws-btn sm icon"
                      onClick={() => moveStep(index, 1)}
                      disabled={index === steps.length - 1}
                      aria-label={`Move step ${index + 1} down`}
                    >
                      <ArrowDown size={12} />
                    </button>
                    <button
                      type="button"
                      className="ws-btn sm danger"
                      onClick={() => setSteps((current) => current.filter((_, i) => i !== index).map((item, i) => (
                        item.input_from !== null && item.input_from !== undefined && item.input_from >= i
                          ? { ...item, input_from: null }
                          : item
                      )))}
                      disabled={steps.length === 1}
                      aria-label={`Remove step ${index + 1}`}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
                <div className="ws-form-stack">
                  <div className="ws-field">
                    <label htmlFor={`step-title-${index}`}>Step title</label>
                    <input
                      id={`step-title-${index}`}
                      className="ws-input"
                      value={step.title}
                      onChange={(event) => updateStep(index, { title: event.target.value })}
                      maxLength={160}
                      placeholder="e.g. Analyse"
                    />
                  </div>
                  <div className="ws-field">
                    <label htmlFor={`step-instruction-${index}`}>Instruction</label>
                    <textarea
                      id={`step-instruction-${index}`}
                      className="ws-textarea"
                      value={step.instruction}
                      onChange={(event) => updateStep(index, { instruction: event.target.value })}
                      maxLength={8000}
                      style={{ minHeight: 64 }}
                      placeholder="What should this step do?"
                    />
                  </div>
                  <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                    <div className="ws-field">
                      <label htmlFor={`step-model-${index}`}>Model</label>
                      <select
                        id={`step-model-${index}`}
                        className="ws-select"
                        value={step.model || ''}
                        onChange={(event) => updateStep(index, { model: event.target.value || null })}
                      >
                        <option value="">Server default</option>
                        {step.model && !models.some((item) => item.id === step.model) ? (
                          <option value={step.model}>{step.model} (current)</option>
                        ) : null}
                        {models.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.label}{item.identity ? ` · ${item.identity}` : ''}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="ws-field">
                      <label htmlFor={`step-input-${index}`}>Input source</label>
                      <select
                        id={`step-input-${index}`}
                        className="ws-select"
                        value={step.input_from === null || step.input_from === undefined ? '' : String(step.input_from)}
                        onChange={(event) =>
                          updateStep(index, {
                            input_from: event.target.value === '' ? null : Number(event.target.value),
                          })
                        }
                        disabled={index === 0}
                      >
                        <option value="">{index === 0 ? 'Workflow input' : 'Previous step output'}</option>
                        {steps.slice(0, index).map((previous, prevIndex) => (
                          <option key={prevIndex} value={prevIndex}>
                            Output of step {prevIndex + 1}: {previous.title || 'Untitled'}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                </div>
              </div>
            ))}

            <div className="ws-note" style={{ marginTop: '0.8rem' }}>
              <strong>Execution preview</strong>
              <ol style={{ marginTop: '0.4rem', paddingLeft: '1.2rem', listStyle: 'decimal' }}>
                {steps.map((step, index) => (
                  <li key={index} style={{ marginBottom: '0.2rem' }}>
                    {step.title || `Step ${index + 1}`} — {selectedModelLabel(step.model)} — input:{' '}
                    {index === 0 || step.input_from === null || step.input_from === undefined
                      ? 'workflow input'
                      : `step ${step.input_from + 1} output`}
                  </li>
                ))}
              </ol>
              <p className="ws-faint" style={{ marginTop: '0.4rem' }}>
                Nothing runs until you press Start run. Each step uses the existing Emberline runtime;
                the backend rejects invalid dependencies and runs steps in order.
              </p>
            </div>
          </section>

          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Run workflow</h2>
              {activeRunId ? <span className="ws-badge hot">Running</span> : <span className="ws-badge">Idle</span>}
            </div>
            {isNew || !selectedId ? (
              <p className="ws-muted">Save the workflow before starting a run.</p>
            ) : (
              <>
                <div className="ws-field">
                  <label htmlFor="workflow-input">Workflow input</label>
                  <textarea
                    id="workflow-input"
                    className="ws-textarea"
                    value={runInput}
                    onChange={(event) => setRunInput(event.target.value)}
                    maxLength={20000}
                    placeholder="Paste the text, document excerpts or question the first step should work from…"
                    disabled={runBusy}
                  />
                </div>
                <div className="ws-row" style={{ marginTop: '0.75rem' }}>
                  <button
                    type="button"
                    className="ws-btn primary"
                    onClick={() => void startRun()}
                    disabled={runBusy || !runInput.trim()}
                  >
                    <Play size={13} /> {runBusy ? 'Run in progress…' : 'Start run'}
                  </button>
                  {activeRunId ? (
                    <button type="button" className="ws-btn danger" onClick={() => void cancelRun()}>
                      <Square size={12} /> Cancel run
                    </button>
                  ) : null}
                </div>

                {run ? (
                  <div style={{ marginTop: '1.2rem' }} aria-live="polite">
                    <div className="ws-row between" style={{ marginBottom: '0.8rem' }}>
                      <strong style={{ fontSize: '0.82rem' }}>Run status</strong>
                      <span className={`ws-badge ${run.status === 'completed' ? 'ok' : ['failed', 'interrupted'].includes(run.status) ? 'warn' : 'hot'}`}>
                        {run.status}
                        {(run.attempt ?? 0) > 1 ? ` · attempt ${run.attempt}` : ''}
                        {run.cancel_requested && ['queued', 'running'].includes(run.status) ? ' · cancel requested' : ''}
                      </span>
                    </div>
                    {run.error ? <div className="ws-error" style={{ marginBottom: '0.8rem' }}>{run.error}</div> : null}
                    {!['queued', 'running'].includes(run.status) ? (
                      <div className="ws-row" style={{ marginBottom: '0.8rem' }}>
                        {run.status !== 'completed' ? (
                          <button type="button" className="ws-btn sm primary" onClick={() => void retryRun()} disabled={runBusy}>
                            <RotateCcw size={12} /> {runBusy ? 'Retrying…' : 'Retry unfinished steps'}
                          </button>
                        ) : null}
                        <button type="button" className="ws-btn sm danger" onClick={() => void deleteRun()} disabled={runBusy}>
                          <Trash2 size={12} /> Delete run
                        </button>
                      </div>
                    ) : null}
                    {run.steps.map((step) => (
                      <div key={step.id} className={`ws-timeline-step ${step.status === 'completed' ? 'done' : step.status === 'running' ? 'running' : step.status === 'failed' ? 'failed' : ''}`}>
                        <div className="ws-timeline-num">{step.position + 1}</div>
                        <div style={{ minWidth: 0 }}>
                          <div className="ws-row between">
                            <strong style={{ fontSize: '0.8rem' }}>{step.title}</strong>
                            <span className="ws-faint">                          {step.status}{step.resolved_model ? ` · ${step.resolved_model}` : ''}{step.status === 'completed' ? ' · kept on retry' : ''}</span>
                          </div>
                          {step.model ? <p className="ws-faint">Requested: {selectedModelLabel(step.model)}</p> : null}
                          {step.output ? (
                            <div className="ws-output" style={{ marginTop: '0.4rem' }}>{step.output}</div>
                          ) : null}
                          {step.error ? <div className="ws-error" style={{ marginTop: '0.4rem' }}>{step.error}</div> : null}
                        </div>
                      </div>
                    ))}
                    {run.output ? (
                      <>
                        <strong style={{ fontSize: '0.82rem' }}>Final output</strong>
                        <div className="ws-output" style={{ marginTop: '0.4rem' }}>{run.output}</div>
                      </>
                    ) : null}
                  </div>
                ) : null}

                {runs.length > 0 ? (
                  <div style={{ marginTop: '1.4rem' }}>
                    <strong style={{ fontSize: '0.82rem' }}>Recent runs</strong>
                    <div className="ws-list">
                      {runs.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          className="ws-list-row"
                          style={{ width: '100%', textAlign: 'left' }}
                          onClick={() => setRun(item)}
                        >
                          <div className="grow">
                            <strong>{item.status}</strong>
                            <p className="meta">{formatDateTime(item.created_at)} · {item.steps.length} steps</p>
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
                <p className="ws-faint" style={{ marginTop: '0.8rem' }}>
                  Retry resumes from the first unfinished step and keeps completed step outputs; it never repeats completed steps.
                  An unfinished or failed step may already have reached the model provider before it failed, so retrying can repeat the provider call for that step. Emberline does not guarantee exactly-once external provider execution.
                  Completed, failed, cancelled and interrupted runs are removed after the configured retention period (30 days by default).
                  Active runs are never purged automatically. Select a terminal run to delete it now.
                </p>
              </>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
