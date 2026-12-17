'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  ArrowRight,
  Boxes,
  Brain,
  FileText,
  FlaskConical,
  FolderKanban,
  Gauge,
  Layers,
  MessageSquarePlus,
  Sparkles,
  Workflow,
} from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate } from '@/lib/phase11-format';
import type { DashboardResponse } from '@/lib/phase11';

const QUICK_ACTIONS = [
  { label: 'New chat', href: '/chat', icon: MessageSquarePlus },
  { label: 'Projects', href: '/projects', icon: FolderKanban },
  { label: 'Prompt Studio', href: '/prompts', icon: FileText },
  { label: 'Workflows', href: '/workflows', icon: Workflow },
  { label: 'Model Forge', href: '/forge', icon: FlaskConical },
];

export function HomeDashboard() {
  const { token, ready } = useAuth();
  const [data, setData] = useState<DashboardResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
      if (ready) setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    phase11Api
      .dashboard(token)
      .then((response) => {
        if (!active) return;
        setData(response);
        setError(null);
      })
      .catch((err) => {
        if (active) setError(errorMessage(err));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, ready]);

  if (loading) {
    return (
      <div className="ws-content">
        <div className="ws-card" aria-busy="true">
          <p className="ws-muted">Loading your workspace…</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="ws-content">
        <div className="ws-card">
          <span className="ws-eyebrow">Dashboard</span>
          <h2>Workspace data is unavailable</h2>
          <p className="ws-muted" style={{ marginTop: '0.5rem' }}>{error}</p>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="ws-content">
        <div className="ws-card">
          <h2>Sign in required</h2>
          <p className="ws-muted" style={{ marginTop: '0.5rem' }}>
            Dashboard data is loaded from your signed-in session only.
          </p>
        </div>
      </div>
    );
  }

  const hasUsage = data.usage.chat_requests + data.usage.generated_images + data.usage.transcriptions > 0;
  const forgeCount = data.forge.counts.datasets + data.forge.counts.experiments + data.forge.counts.evaluations + data.forge.counts.artifacts;

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">{data.workspace.name}</span>
          <h1>Welcome back, {data.name}.</h1>
          <p>Your conversations, projects, prompts and model work in one place.</p>
        </div>
        <div className="ws-row">
          {QUICK_ACTIONS.map((action) => {
            const Icon = action.icon;
            return (
              <Link key={action.href} href={action.href} className="ws-btn" style={{ textDecoration: 'none' }}>
                <Icon size={13} />
                {action.label}
              </Link>
            );
          })}
        </div>
      </div>

      {!data.profile.onboarding_completed ? (
        <div className="ws-card" style={{ marginBottom: '1rem', borderColor: 'rgba(224,74,50,0.3)' }}>
          <div className="ws-row between">
            <div>
              <strong style={{ fontSize: '0.86rem' }}>Finish setting up your workspace</strong>
              <p className="ws-muted">
                Choose a display name, workspace name and default response style. Optional steps can
                be skipped.
              </p>
            </div>
            <Link href="/onboarding" className="ws-btn primary" style={{ textDecoration: 'none' }}>
              Continue onboarding
            </Link>
          </div>
        </div>
      ) : null}

      <div className="ws-grid four" style={{ marginBottom: '1rem' }}>
        <div className="ws-card ws-kpi">
          <span>Conversations</span>
          <strong>{data.counts.conversations}</strong>
          <small>Saved to your account</small>
        </div>
        <div className="ws-card ws-kpi">
          <span>Projects</span>
          <strong>{data.counts.projects}</strong>
          <small>Personal workspaces</small>
        </div>
        <div className="ws-card ws-kpi">
          <span>Saved prompts</span>
          <strong>{data.counts.prompts}</strong>
          <small>{data.favorite_prompts.length} favorite shown below</small>
        </div>
        <div className="ws-card ws-kpi">
          <span>Memory entries</span>
          <strong>{data.counts.memories}</strong>
          <small>{data.preferences.memory_enabled ? 'Memory is enabled' : 'Memory is disabled'}</small>
        </div>
      </div>

      <div className="ws-grid sidebar">
        <div className="ws-grid" style={{ gap: '1rem' }}>
          <section className="ws-card" aria-labelledby="home-conversations">
            <div className="ws-card-head">
              <h2 id="home-conversations">Continue a recent conversation</h2>
              <Link href="/chat" className="ws-link" style={{ fontSize: '0.7rem', textDecoration: 'none' }}>
                All conversations <ArrowRight size={11} style={{ display: 'inline' }} />
              </Link>
            </div>
            {data.recent_conversations.length === 0 ? (
              <div className="ws-empty">
                <h3>No conversations yet</h3>
                <p>Start a thread and it will appear here with the model that answered.</p>
                <Link href="/chat" className="ws-btn primary" style={{ textDecoration: 'none' }}>
                  Start a chat
                </Link>
              </div>
            ) : (
              <div className="ws-list">
                {data.recent_conversations.map((item) => (
                  <Link
                    key={item.id}
                    href={item.project_id ? `/chat?project=${item.project_id}` : '/chat'}
                    className="ws-list-row"
                    style={{ textDecoration: 'none' }}
                  >
                    <div className="grow">
                      <strong>{item.title}</strong>
                      <p className="meta">
                        {item.model || 'Model not recorded'} · {formatDate(item.updated_at)}
                        {item.project_id ? ' · Project conversation' : ''}
                      </p>
                    </div>
                    <ArrowRight size={14} style={{ color: 'var(--faint)', marginTop: 3 }} />
                  </Link>
                ))}
              </div>
            )}
          </section>

          <section className="ws-card" aria-labelledby="home-projects">
            <div className="ws-card-head">
              <h2 id="home-projects">Recent projects</h2>
              <Link href="/projects" className="ws-link" style={{ fontSize: '0.7rem', textDecoration: 'none' }}>
                All projects <ArrowRight size={11} style={{ display: 'inline' }} />
              </Link>
            </div>
            {data.recent_projects.length === 0 ? (
              <div className="ws-empty">
                <h3>No projects yet</h3>
                <p>Projects group instructions, documents and conversations without mixing context.</p>
                <Link href="/projects" className="ws-btn" style={{ textDecoration: 'none' }}>
                  Create a project
                </Link>
              </div>
            ) : (
              <div className="ws-list">
                {data.recent_projects.map((project) => (
                  <Link
                    key={project.id}
                    href={`/projects/${project.id}`}
                    className="ws-list-row"
                    style={{ textDecoration: 'none' }}
                  >
                    <div className="grow">
                      <strong>{project.name}</strong>
                      <p>{project.description || 'No description'}</p>
                      <p className="meta">
                        {project.conversation_count} conversations · {project.document_count} documents ·{' '}
                        {formatDate(project.updated_at)}
                      </p>
                    </div>
                    <ArrowRight size={14} style={{ color: 'var(--faint)', marginTop: 3 }} />
                  </Link>
                ))}
              </div>
            )}
          </section>
        </div>

        <div className="ws-grid" style={{ gap: '1rem' }}>
          <section className="ws-card" aria-labelledby="home-models">
            <div className="ws-card-head">
              <h2 id="home-models">Recently used models</h2>
              <span className="ws-badge">Recorded usage</span>
            </div>
            {data.usage.recent_models.length === 0 ? (
              <p className="ws-muted">
                No recorded chat usage yet. Model usage appears only after real requests are logged.
              </p>
            ) : (
              <div className="ws-list">
                {data.usage.recent_models.map((model) => (
                  <div key={`${model.provider}-${model.model}`} className="ws-list-row">
                    <div className="grow">
                      <strong>{model.model}</strong>
                      <p className="meta">
                        {model.provider} · {model.uses} request{model.uses === 1 ? '' : 's'} · last used{' '}
                        {formatDate(model.last_used)}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}
            <div className="ws-row" style={{ marginTop: '0.9rem', gap: '1.2rem' }}>
              <div className="ws-kpi">
                <span>Chat requests</span>
                <strong style={{ fontSize: '1.3rem' }}>{data.usage.chat_requests}</strong>
              </div>
              <div className="ws-kpi">
                <span>Images</span>
                <strong style={{ fontSize: '1.3rem' }}>{data.usage.generated_images}</strong>
              </div>
              <div className="ws-kpi">
                <span>Transcriptions</span>
                <strong style={{ fontSize: '1.3rem' }}>{data.usage.transcriptions}</strong>
              </div>
            </div>
            <p className="ws-faint" style={{ marginTop: '0.6rem' }}>
              Token totals and cost savings: not recorded by this deployment.
            </p>
            {!hasUsage ? (
              <p className="ws-faint" style={{ marginTop: '0.35rem' }}>
                Usage counters start at zero until the backend records real activity.
              </p>
            ) : null}
          </section>

          <section className="ws-card" aria-labelledby="home-prompt-docs">
            <div className="ws-card-head">
              <h2 id="home-prompt-docs">Saved prompts</h2>
              <Link href="/prompts" className="ws-link" style={{ fontSize: '0.7rem', textDecoration: 'none' }}>
                Prompt Studio <ArrowRight size={11} style={{ display: 'inline' }} />
              </Link>
            </div>
            {data.favorite_prompts.length === 0 ? (
              <p className="ws-muted">
                No favorite prompts yet. Mark a prompt as favorite in Prompt Studio to pin it here.
              </p>
            ) : (
              <div className="ws-list">
                {data.favorite_prompts.map((prompt) => (
                  <Link
                    key={prompt.id}
                    href={`/prompts?prompt=${prompt.id}`}
                    className="ws-list-row"
                    style={{ textDecoration: 'none' }}
                  >
                    <div className="grow">
                      <strong>{prompt.title}</strong>
                      <p className="meta">{prompt.category} · {formatDate(prompt.updated_at)}</p>
                    </div>
                  </Link>
                ))}
              </div>
            )}

            <div className="ws-card-head" style={{ marginTop: '1.2rem' }}>
              <h2>Recent documents</h2>
              <Link href="/library" className="ws-link" style={{ fontSize: '0.7rem', textDecoration: 'none' }}>
                Library <ArrowRight size={11} style={{ display: 'inline' }} />
              </Link>
            </div>
            {data.recent_documents.length === 0 ? (
              <p className="ws-muted">No documents uploaded yet. Add documents from Knowledge Library or chat.</p>
            ) : (
              <div className="ws-list">
                {data.recent_documents.map((doc) => (
                  <Link key={doc.id} href="/library" className="ws-list-row" style={{ textDecoration: 'none' }}>
                    <Layers size={14} style={{ color: 'var(--faint)', marginTop: 3 }} />
                    <div className="grow">
                      <strong>{doc.filename}</strong>
                      <p className="meta">{doc.page_count} pages · {formatDate(doc.created_at)}</p>
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </section>

          <section className="ws-card" aria-labelledby="home-forge">
            <div className="ws-card-head">
              <h2 id="home-forge">Model Forge</h2>
              <Link href="/forge" className="ws-link" style={{ fontSize: '0.7rem', textDecoration: 'none' }}>
                Open Forge <ArrowRight size={11} style={{ display: 'inline' }} />
              </Link>
            </div>
            {forgeCount === 0 ? (
              <p className="ws-muted">
                No Forge records yet. Datasets, experiments, evaluations and artifacts will appear here
                as they are created.
              </p>
            ) : (
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-faint">Datasets: {data.forge.counts.datasets}</div>
                <div className="ws-faint">Experiments: {data.forge.counts.experiments}</div>
                <div className="ws-faint">Evaluations: {data.forge.counts.evaluations}</div>
                <div className="ws-faint">Artifacts: {data.forge.counts.artifacts}</div>
              </div>
            )}
            <div className="ws-row" style={{ marginTop: '0.9rem', gap: '0.5rem' }}>
              <FlaskConical size={13} style={{ color: 'var(--copper)' }} />
              <span className="ws-faint">
                Training environment: external GPU required. The production API never runs training.
              </span>
            </div>
            {data.forge.latest_experiment ? (
              <p className="ws-muted" style={{ marginTop: '0.55rem' }}>
                Latest experiment: <strong>{data.forge.latest_experiment.name}</strong> ·{' '}
                {data.forge.latest_experiment.status} · {data.forge.latest_experiment.base_model}
              </p>
            ) : null}
            {data.forge.latest_artifact ? (
              <p className="ws-muted" style={{ marginTop: '0.3rem' }}>
                Latest artifact: <span className="ws-mono">{data.forge.latest_artifact.identity}</span> v
                {data.forge.latest_artifact.version} · {data.forge.latest_artifact.release_state}
              </p>
            ) : null}
            <div className="ws-row" style={{ marginTop: '0.8rem' }}>
              <Link href="/forge?tab=evaluations" className="ws-btn sm" style={{ textDecoration: 'none' }}>
                <Gauge size={12} /> Evaluation Lab
              </Link>
              <Link href="/forge?tab=datasets" className="ws-btn sm" style={{ textDecoration: 'none' }}>
                <Sparkles size={12} /> Dataset Studio
              </Link>
              <Link href="/models" className="ws-btn sm" style={{ textDecoration: 'none' }}>
                <Boxes size={12} /> Model Hub
              </Link>
              <Link href="/memory" className="ws-btn sm" style={{ textDecoration: 'none' }}>
                <Brain size={12} /> Memory
              </Link>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
