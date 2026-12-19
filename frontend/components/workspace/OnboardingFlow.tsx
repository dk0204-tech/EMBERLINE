'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  AudioLines,
  Boxes,
  BrainCircuit,
  Check,
  FileText,
  FlaskConical,
  FolderKanban,
  Image as ImageIcon,
  Layers,
  MessageSquare,
  Sparkles,
} from 'lucide-react';
import { BrandMark } from '@/components/shared/BrandMark';
import { useAuth } from '@/hooks/useAuth';
import { useSettings } from '@/hooks/useSettings';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage } from '@/lib/phase11-format';
import type { ModelInfo } from '@/lib/types';

const MODES: { value: 'fast' | 'balanced' | 'deep'; title: string; detail: string }[] = [
  { value: 'fast', title: 'Fast', detail: 'Shorter, quicker answers for everyday questions.' },
  { value: 'balanced', title: 'Balanced', detail: 'A measured default for most work.' },
  { value: 'deep', title: 'Deep', detail: 'More thorough reasoning and longer answers when useful.' },
];

const CAPABILITIES = [
  { title: 'Chat', detail: 'Streaming conversation with manual model choice and document context.', icon: MessageSquare },
  { title: 'Projects', detail: 'Instructions, documents and conversations kept separate per project.', icon: FolderKanban },
  { title: 'Knowledge Library', detail: 'Upload documents and retrieve cited passages from your own files.', icon: Layers },
  { title: 'Prompt Studio', detail: 'Reusable prompts with variables, versions and direct execution.', icon: FileText },
  { title: 'Workflow Studio', detail: 'Controlled sequential AI steps with visible status and cancellation.', icon: Sparkles },
  { title: 'Image Studio & Audio', detail: 'Image generation, speech, transcription and recording tools.', icon: ImageIcon },
  { title: 'Model Hub', detail: 'Curated model identities, local inference and provider status.', icon: Boxes },
  { title: 'Model Forge', detail: 'Dataset validation, external GPU fine-tuning, evaluation and artifact lineage.', icon: FlaskConical },
  { title: 'User-controlled memory', detail: 'Explicit notes you can view, edit, delete or disable at any time.', icon: BrainCircuit },
  { title: 'Audio workspace', detail: 'Speech and transcription stay under your control.', icon: AudioLines },
];

export function OnboardingFlow() {
  const router = useRouter();
  const { token, ready } = useAuth();
  const { update } = useSettings();
  const [step, setStep] = useState(0);
  const [displayName, setDisplayName] = useState('');
  const [workspaceName, setWorkspaceName] = useState('Personal workspace');
  const [mode, setMode] = useState<'fast' | 'balanced' | 'deep'>('balanced');
  const [model, setModel] = useState<string>('');
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [modelsNote, setModelsNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api
      .models()
      .then((data) => {
        if (!active) return;
        setModels(data.models.filter((item) => item.execution_mode !== 'local'));
      })
      .catch(() => {
        if (active) setModelsNote('Model catalogue is unavailable. The server default will be kept.');
      });
    if (token) {
      phase11Api
        .profile(token)
        .then((profile) => {
          if (!active) return;
          // Returning users who already finished onboarding go straight to
          // the dashboard instead of seeing the first-time flow again.
          if (profile.profile.onboarding_completed) {
            router.replace('/home');
            return;
          }
          if (profile.profile.display_name) setDisplayName(profile.profile.display_name);
          if (profile.workspace.name) setWorkspaceName(profile.workspace.name);
          setMode(profile.preferences.default_response_mode || 'balanced');
          setModel(profile.preferences.default_model || '');
        })
        .catch(() => undefined);
    }
    return () => {
      active = false;
    };
  }, [token, router]);

  const finish = async (skip = false) => {
    if (!token) {
      setError('Your session is not ready. Refresh the page and try again.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (skip) {
        await phase11Api.updateProfile(token, { onboarding_completed: true });
      } else {
        const cleanName = displayName.trim();
        const cleanWorkspace = workspaceName.trim() || 'Personal workspace';
        update({ responseMode: mode });
        await phase11Api.updateProfile(token, {
          display_name: cleanName || null,
          workspace_name: cleanWorkspace,
          onboarding_completed: true,
          preferences: {
            default_response_mode: mode,
            default_model: model || null,
          },
        });
      }
      router.replace('/home');
      router.refresh();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const totalSteps = 6;
  const next = () => setStep((current) => Math.min(totalSteps - 1, current + 1));
  const back = () => setStep((current) => Math.max(0, current - 1));

  if (!ready) {
    return (
      <div className="onboard-shell">
        <div className="onboard-body">
          <div className="onboard-card">
            <p className="ws-muted">Preparing onboarding…</p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="onboard-shell">
      <div className="onboard-top">
        <Link href="/home" className="auth-brand">
          <BrandMark size={24} />
          <span>Emberline</span>
        </Link>
        <button type="button" className="auth-link" onClick={() => void finish(true)} disabled={busy}>
          Skip setup
        </button>
      </div>
      <div className="onboard-body">
        <div className="onboard-card">
          <div className="onboard-progress" aria-label={`Step ${step + 1} of ${totalSteps}`}>
            {Array.from({ length: totalSteps }).map((_, index) => (
              <span key={index} className={index <= step ? 'on' : ''} />
            ))}
          </div>

          {step === 0 ? (
            <>
              <span className="ws-eyebrow">Step 1 · Welcome</span>
              <h1>Welcome to Emberline.</h1>
              <p className="onboard-lead">
                A personal AI workspace for conversation, documents, reusable prompts, controlled
                workflows and your own evaluated models. This setup takes about a minute, and every
                step is optional.
              </p>
            </>
          ) : null}

          {step === 1 ? (
            <>
              <span className="ws-eyebrow">Step 2 · Display name</span>
              <h1>What should Emberline call you?</h1>
              <p className="onboard-lead">
                Only a display name is used. You can leave this blank and change it later in Account.
              </p>
              <div className="ws-field" style={{ marginTop: '1.4rem', maxWidth: '420px' }}>
                <label htmlFor="onboard-name">Display name</label>
                <input
                  id="onboard-name"
                  className="ws-input"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value.slice(0, 80))}
                  placeholder="e.g. Alex"
                  autoComplete="nickname"
                  autoFocus
                />
              </div>
            </>
          ) : null}

          {step === 2 ? (
            <>
              <span className="ws-eyebrow">Step 3 · Workspace</span>
              <h1>Name your personal workspace.</h1>
              <p className="onboard-lead">
                This is your private space. It starts as “Personal workspace” and can be renamed at
                any time.
              </p>
              <div className="ws-field" style={{ marginTop: '1.4rem', maxWidth: '420px' }}>
                <label htmlFor="onboard-workspace">Workspace name</label>
                <input
                  id="onboard-workspace"
                  className="ws-input"
                  value={workspaceName}
                  onChange={(event) => setWorkspaceName(event.target.value.slice(0, 80))}
                  placeholder="Personal workspace"
                  autoFocus
                />
              </div>
            </>
          ) : null}

          {step === 3 ? (
            <>
              <span className="ws-eyebrow">Step 4 · Chat behavior</span>
              <h1>Choose a default response style.</h1>
              <p className="onboard-lead">
                This sets the default response mode. You can still change it per conversation in the
                composer.
              </p>
              <div className="choice-grid" role="radiogroup" aria-label="Default response mode">
                {MODES.map((item) => (
                  <button
                    key={item.value}
                    type="button"
                    role="radio"
                    aria-checked={mode === item.value}
                    className={`choice ${mode === item.value ? 'active' : ''}`}
                    onClick={() => setMode(item.value)}
                  >
                    <strong>{item.title}</strong>
                    <span>{item.detail}</span>
                  </button>
                ))}
              </div>
            </>
          ) : null}

          {step === 4 ? (
            <>
              <span className="ws-eyebrow">Step 5 · Default model</span>
              <h1>Pick an initial model.</h1>
              <p className="onboard-lead">
                Keep the server default or choose an available curated model. Manual selection in chat
                always wins, and Emberline will never silently substitute a different model.
              </p>
              <div className="ws-field" style={{ marginTop: '1.4rem', maxWidth: '520px' }}>
                <label htmlFor="onboard-model">Default model</label>
                <select
                  id="onboard-model"
                  className="ws-select"
                  value={model}
                  onChange={(event) => setModel(event.target.value)}
                >
                  <option value="">Server default (recommended)</option>
                  {models.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                      {item.identity ? ` · ${item.identity}` : ''} ({item.provider})
                    </option>
                  ))}
                </select>
                {modelsNote ? <span className="hint">{modelsNote}</span> : null}
              </div>
            </>
          ) : null}

          {step === 5 ? (
            <>
              <span className="ws-eyebrow">Step 6 · Capabilities</span>
              <h1>Your workspace is ready.</h1>
              <p className="onboard-lead">
                These are the areas available from the sidebar. The four curated dk_* identities stay
                intact; Forge candidates are developed and evaluated separately.
              </p>
              <div className="onboard-caps">
                {CAPABILITIES.map((item) => {
                  const Icon = item.icon;
                  return (
                    <div key={item.title}>
                      <Icon size={15} aria-hidden="true" />
                      <div>
                        <strong>{item.title}</strong>
                        {item.detail}
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          ) : null}

          {error ? (
            <div className="auth-alert" role="alert" style={{ marginTop: '1.2rem' }}>
              {error}
            </div>
          ) : null}

          <div className="onboard-actions">
            <div className="ws-row">
              {step > 0 ? (
                <button type="button" className="ws-btn" onClick={back} disabled={busy}>
                  Back
                </button>
              ) : (
                <span />
              )}
              <button type="button" className="ws-btn" onClick={() => void finish(true)} disabled={busy}>
                Skip setup
              </button>
            </div>
            {step < totalSteps - 1 ? (
              <button type="button" className="ws-btn primary" onClick={next}>
                {step === 1 && !displayName.trim() ? 'Skip this step' : 'Continue'}
              </button>
            ) : (
              <button
                type="button"
                className="ws-btn primary"
                onClick={() => void finish(false)}
                disabled={busy}
              >
                {busy ? 'Saving…' : (
                  <>
                    <Check size={14} /> Enter workspace
                  </>
                )}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
