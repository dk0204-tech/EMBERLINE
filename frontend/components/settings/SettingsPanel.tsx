'use client';

import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useEffect, useState } from 'react';
import { ArrowLeft, Boxes, Check, Download, LogIn, LogOut, RefreshCw, Trash2 } from 'lucide-react';
import { BALL_PRESET_META } from '@/lib/presets';
import { Dialog } from '@/components/shared/Dialog';
import { BrandMark } from '@/components/shared/BrandMark';
import { brand } from '@/lib/brand';
import { useAuth } from '@/hooks/useAuth';
import { useSettings, type QualityChoice } from '@/hooks/useSettings';
import { TASK_OPTIONS, type TaskId } from '@/lib/orchestration';
import { api } from '@/lib/api';
import { DK_DELTA_MODEL_INFO } from '@/lib/local-inference/model-config';
import { audioModelOptionLabel, type AudioModelInfo } from '@/lib/audio';
import type { ModelInfo, ProviderStatus, PublicConfig } from '@/lib/types';

const Ball = dynamic(() => import('@/components/ai/CrystalizedBall'), {
  ssr: false,
  loading: () => <div className="ball-fallback" aria-hidden="true" />,
});

const QUALITIES: { value: QualityChoice; label: string }[] = [
  { value: 'auto', label: 'Auto' },
  { value: 'high', label: 'High' },
  { value: 'balanced', label: 'Balanced' },
  { value: 'low', label: 'Low' },
];

export function SettingsPanel() {
  const { settings, update, reducedMotion } = useSettings();
  const { user, token, enabled: authEnabled, signIn, signUp, signOut } = useAuth();
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [authOpen, setAuthOpen] = useState(false);
  const [mode, setMode] = useState<'signin' | 'signup'>('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [providers, setProviders] = useState<Record<string, ProviderStatus>>({});
  const [providersBusy, setProvidersBusy] = useState(false);
  const [accountMessage, setAccountMessage] = useState<string | null>(null);
  const [audioModels, setAudioModels] = useState<AudioModelInfo[]>([]);

  const loadProviders = async (refresh = false) => {
    setProvidersBusy(true);
    try {
      const data = await api.providerHealth(refresh);
      setProviders(data.providers);
    } catch {
      /* the status panel is optional */
    } finally {
      setProvidersBusy(false);
    }
  };

  useEffect(() => {
    api.publicConfig().then(setConfig).catch(() => undefined);
    api.models().then((data) => setModels(data.models)).catch(() => undefined);
    api.audioModels().then((data) => setAudioModels(data.models)).catch(() => undefined);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial provider fetch on mount
    void loadProviders();
  }, []);

  const exportData = async () => {
    if (!user) return;
    setAccountMessage(null);
    try {
      if (!token) throw new Error('Sign in again to export your data.');
      const blob = await api.exportAccount(token);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'emberline-account-export.tar.gz';
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (error) {
      setAccountMessage((error as Error).message);
    }
  };

  const removeAccount = async () => {
    if (!user) return;
    if (!window.confirm('Delete your account and all conversations, documents, images and saved transcripts? This cannot be undone.')) {
      return;
    }
    setAccountMessage(null);
    try {
      if (!token) throw new Error('Sign in again to delete your account.');
      const result = await api.deleteAccount(token);
      if (result.status === 'completed') {
        await signOut();
        setAccountMessage('Your account data was deleted.');
      } else {
        setAccountMessage(
          `Deletion is ${result.status}. Some cleanup is still pending; try again in a moment.`,
        );
      }
    } catch (error) {
      setAccountMessage((error as Error).message);
    }
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const result = mode === 'signin' ? await signIn(email, password) : await signUp(email, password);
      if (result.error) setMessage(result.error);
      else if (result.message) setMessage(result.message);
      else {
        setAuthOpen(false);
        setPassword('');
      }
    } finally {
      setBusy(false);
    }
  };

  const presets = BALL_PRESET_META;
  const transcriptionModels = audioModels.filter((item) => item.task === 'transcription');
  const speechModels = audioModels.filter((item) => item.task === 'speech');
  const defaultSpeech = speechModels.find((item) => item.id === settings.audioDefaultSpeechModel);
  const voiceOptions = defaultSpeech?.voices ?? [];

  return (
    <div className="min-h-[100dvh]">
      <header className="app-topbar sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-[var(--hairline-soft)] px-4 py-3 backdrop-blur-md md:px-6">
        <div className="flex items-center gap-3">
          <Link href="/" className="icon-btn" aria-label="Back to landing page">
            <ArrowLeft size={15} />
          </Link>
          <BrandMark size={24} />
          <span className="font-display text-sm uppercase tracking-[0.2em]">{brand.name}</span>
          <span className="hidden text-[0.65rem] uppercase tracking-[0.16em] text-[var(--faint)] sm:inline">Settings</span>
        </div>
        <div className="flex gap-1">
          <Link href="/chat" className="btn-ghost !hidden !px-3 !py-1.5 !text-[0.7rem] sm:!inline-flex">
            Workspace
          </Link>
          <Link href="/models" className="btn-ghost !hidden !px-3 !py-1.5 !text-[0.7rem] sm:!inline-flex">
            <Boxes size={13} />
            Model Hub
          </Link>
          <Link href="/images" className="btn-ghost !hidden !px-3 !py-1.5 !text-[0.7rem] sm:!inline-flex">
            Image Studio
          </Link>
        </div>
      </header>

      <main className="settings-page">
        <h1 className="display text-4xl">Settings</h1>
        <p className="mt-3 text-sm text-[var(--muted)]">
          Tune the visual core, motion and account. Changes apply immediately and stay in this browser.
        </p>

        <section className="settings-section" aria-labelledby="appearance-title">
          <h2 id="appearance-title">Appearance</h2>
          <div className="settings-row">
            <div>
              <p className="label m-0">Theme</p>
              <p>Dark is the intended cinema. Light is a warm paper equivalent.</p>
            </div>
            <div className="flex gap-2">
              {(['dark', 'light'] as const).map((theme) => (
                <button
                  key={theme}
                  type="button"
                  className="chip capitalize"
                  data-active={settings.theme === theme}
                  onClick={() => update({ theme })}
                >
                  {theme}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-5 flex flex-col gap-4 sm:flex-row sm:items-start">
            <div className="h-28 w-28 flex-none self-center overflow-hidden rounded-full border border-[var(--hairline)] sm:self-start">
              <Ball
                preset={settings.preset}
                theme={settings.theme}
                particleCount={4000}
                speed={1}
                interactive={false}
                intro
                paused={reducedMotion}
              />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm">Crystalized core preset</p>
              <p className="mt-1 text-[0.7rem] text-[var(--faint)]">
                Select one of the eight original presets. Ember is the Emberline default.
              </p>
              <div className="preset-grid">
                {presets.map((preset) => (
                  <button
                    key={preset.name}
                    type="button"
                    className="preset"
                    data-active={settings.preset === preset.name}
                    onClick={() => update({ preset: preset.name })}
                  >
                    <span className="swatch" style={{ background: preset.color, color: preset.color }} />
                    <span className="capitalize">{preset.name}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </section>

        <section className="settings-section" aria-labelledby="motion-title">
          <h2 id="motion-title">Motion and performance</h2>
          <div className="settings-row">
            <div>
              <p className="label m-0">Animation quality</p>
              <p>Auto adapts particle counts to screen size and device pixel ratio.</p>
            </div>
            <div className="chip-row !mt-0">
              {QUALITIES.map((quality) => (
                <button
                  key={quality.value}
                  type="button"
                  className="chip"
                  data-active={settings.quality === quality.value}
                  onClick={() => update({ quality: quality.value })}
                >
                  {quality.label}
                </button>
              ))}
            </div>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Reduced motion</p>
              <p>Turns off the intro, orb motion and reveal animations. The system preference is always respected.</p>
            </div>
            <button
              type="button"
              className="toggle"
              data-on={settings.reducedMotion}
              aria-pressed={settings.reducedMotion}
              aria-label="Toggle reduced motion"
              onClick={() => update({ reducedMotion: !settings.reducedMotion })}
            />
          </div>
        </section>

        <section className="settings-section" aria-labelledby="account-title">
          <h2 id="account-title">Account</h2>
          {!authEnabled ? (
            <p className="notice mt-3">
              Authentication is not configured on this deployment. Guest mode keeps conversations in this
              browser only. Set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY to enable accounts.
            </p>
          ) : user ? (
            <>
              <div className="settings-row">
                <div>
                  <p className="label m-0">{user.email}</p>
                  <p>Conversations and image records are stored in Supabase under this account.</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn-ghost !text-xs" onClick={() => void exportData()}>
                    <Download size={13} />
                    Export data
                  </button>
                  <button type="button" className="btn-ghost !text-xs" onClick={() => void removeAccount()}>
                    <Trash2 size={13} />
                    Delete account
                  </button>
                  <button type="button" className="btn-ghost !text-xs" onClick={() => void signOut()}>
                    <LogOut size={13} />
                    Sign out
                  </button>
                </div>
              </div>
              {accountMessage ? (
                <p className="mt-2 text-[0.7rem] text-[var(--muted)]">{accountMessage}</p>
              ) : null}
            </>
          ) : (
            <div className="settings-row">
              <div>
                <p className="label m-0">Not signed in</p>
                <p>Sign in to keep history across devices. Guest history stays local.</p>
              </div>
              <button
                type="button"
                className="btn-ghost !text-xs"
                onClick={() => {
                  setAuthOpen(true);
                  setMessage(null);
                }}
              >
                <LogIn size={13} />
                Sign in
              </button>
            </div>
          )}
        </section>

        <section className="settings-section" aria-labelledby="providers-title">
          <h2 id="providers-title">Providers and capabilities</h2>
          <div className="settings-row">
            <div>
              <p className="label m-0">Inference</p>
              <p>Model API keys are held by the backend only.</p>
            </div>
            <button
              type="button"
              className="btn-ghost !px-3 !py-1.5 !text-[0.68rem]"
              onClick={() => void loadProviders(true)}
              disabled={providersBusy}
            >
              <RefreshCw size={12} className={providersBusy ? 'animate-spin' : ''} />
              Check providers
            </button>
          </div>
          {Object.entries(providers).length ? (
            <div className="mt-3 grid gap-2 sm:grid-cols-3">
              {Object.entries(providers).map(([name, status]) => (
                <div
                  key={name}
                  className="rounded-lg border border-[var(--hairline-soft)] p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <p className="m-0 text-[0.72rem] font-medium capitalize">{name}</p>
                    <span
                      className="h-1.5 w-1.5 rounded-full"
                      style={{
                        background: status.available
                          ? 'var(--apricot)'
                          : status.configured
                            ? '#e8806a'
                            : 'var(--faint)',
                      }}
                      aria-hidden="true"
                    />
                  </div>
                  <p className="mt-1 text-[0.66rem] text-[var(--muted)]">
                    {status.available
                      ? 'Available'
                      : status.configured
                        ? 'Configured · unverified'
                        : 'Not configured'}
                  </p>
                  <p className="mt-1 text-[0.62rem] text-[var(--faint)]">
                    {status.capabilities.join(' · ') || 'No capabilities reported'}
                  </p>
                  {status.models.length ? (
                    <p className="mt-1 text-[0.62rem] text-[var(--faint)]">
                      {status.models.map((item) => item.id).join(', ')}
                    </p>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-3 text-[0.68rem] text-[var(--faint)]">
              Provider health is unavailable. Keys are configured on the backend only.
            </p>
          )}
          <div className="settings-row">
            <div>
              <p className="label m-0">Model list</p>
              <p>
                {[...models, DK_DELTA_MODEL_INFO]
                  .filter((model, index, list) => list.findIndex((item) => item.id === model.id) === index)
                  .map((model) => `${model.label} (${model.provider}${model.vision ? ', vision' : ''})`)
                  .join(' · ')}
              </p>
            </div>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Provider fallback</p>
              <p>If the selected provider has a transient failure before any text arrives, try another configured free-tier provider. The answer shows the provider that was used. A paid provider is never selected by this switch.</p>
            </div>
            <button
              type="button"
              className="toggle"
              data-on={settings.allowFallback}
              aria-pressed={settings.allowFallback}
              aria-label="Toggle provider fallback"
              onClick={() => update({ allowFallback: !settings.allowFallback })}
            />
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Image generation</p>
              <p>
                Cloudflare Workers AI ·{' '}
                {config ? config.image_model_label || config.image_model : 'checking…'}
              </p>
            </div>
            <span className="text-xs text-[var(--muted)]">
              {config ? (config.image_generation_enabled ? 'Configured' : 'Not configured') : 'Checking…'}
            </span>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Document OCR</p>
              <p>Self-hosted Tesseract 5 and PyMuPDF on the backend.</p>
            </div>
            <span className="flex items-center gap-1 text-xs text-[var(--muted)]">
              {config?.ocr_enabled ? <Check size={13} className="text-[var(--apricot)]" /> : null}
              {config ? (config.ocr_enabled ? 'Available' : 'Engine unavailable') : 'Checking…'}
            </span>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">History storage</p>
              <p>Supabase PostgreSQL with Row Level Security.</p>
            </div>
            <span className="text-xs text-[var(--muted)]">
              {config ? (config.persistence_enabled ? 'Cloud storage on' : 'Guest mode') : 'Checking…'}
            </span>
          </div>
        </section>

        <section className="settings-section" aria-labelledby="audio-title">
          <h2 id="audio-title">Voice &amp; audio</h2>
          <div className="settings-row">
            <div>
              <p className="label m-0">Send transcript automatically</p>
              <p>
                Off by default. When off, a transcript is inserted into the composer for review and
                you choose when to send it. Audio itself is never sent to a text-only model.
              </p>
            </div>
            <button
              type="button"
              className="toggle"
              data-on={settings.audioAutoSendTranscript}
              aria-pressed={settings.audioAutoSendTranscript}
              aria-label="Toggle automatic transcript sending"
              onClick={() => update({ audioAutoSendTranscript: !settings.audioAutoSendTranscript })}
            />
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Save transcripts by default</p>
              <p>
                Off by default. Audio is never stored. When on and signed in, transcription requests
                opt into saving the transcript text with your account. You can delete saved
                transcripts from the Audio workspace.
              </p>
            </div>
            <button
              type="button"
              className="toggle"
              data-on={settings.audioRetainTranscripts}
              aria-pressed={settings.audioRetainTranscripts}
              aria-label="Toggle transcript retention default"
              onClick={() => update({ audioRetainTranscripts: !settings.audioRetainTranscripts })}
            />
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Default transcription model</p>
              <p>Used to preselect a model in the Audio workspace. Manual selection always wins.</p>
            </div>
            <select
              className="input !w-auto min-w-[13rem]"
              value={settings.audioDefaultTranscriptionModel}
              onChange={(event) => update({ audioDefaultTranscriptionModel: event.target.value })}
              aria-label="Default transcription model"
            >
              <option value="">First available</option>
              {transcriptionModels.map((item) => (
                <option key={item.id} value={item.id} disabled={!item.available}>
                  {audioModelOptionLabel(item)}
                </option>
              ))}
            </select>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Default speech model</p>
              <p>Used by the Speak workspace and the optional chat read-aloud action.</p>
            </div>
            <select
              className="input !w-auto min-w-[13rem]"
              value={settings.audioDefaultSpeechModel}
              onChange={(event) =>
                update({ audioDefaultSpeechModel: event.target.value, audioDefaultVoice: '' })
              }
              aria-label="Default speech model"
            >
              <option value="">First available</option>
              {speechModels.map((item) => (
                <option key={item.id} value={item.id} disabled={!item.available}>
                  {audioModelOptionLabel(item)}
                </option>
              ))}
            </select>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Default voice</p>
              <p>Only voices documented or returned by the selected provider are listed.</p>
            </div>
            <select
              className="input !w-auto min-w-[13rem]"
              value={settings.audioDefaultVoice}
              onChange={(event) => update({ audioDefaultVoice: event.target.value })}
              aria-label="Default voice"
              disabled={voiceOptions.length === 0}
            >
              <option value="">First available</option>
              {voiceOptions.map((voice) => (
                <option key={voice.id} value={voice.id}>
                  {voice.label}
                  {voice.language ? ` · ${voice.language}` : ''}
                </option>
              ))}
            </select>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Audio execution preference</p>
              <p>
                Preferences can exclude a model. No local audio runtime ships in this release, so
                local-only leaves hosted audio ineligible instead of substituting one.
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {(['balanced', 'hosted', 'local-only', 'privacy-first'] as const).map((value) => (
                <button
                  key={value}
                  type="button"
                  className="chip capitalize"
                  data-active={settings.audioExecutionPreference === value}
                  onClick={() => update({ audioExecutionPreference: value })}
                >
                  {value}
                </button>
              ))}
            </div>
          </div>
        </section>

        <section className="settings-section" aria-labelledby="orchestration-title">
          <h2 id="orchestration-title">Model orchestration</h2>
          <div className="settings-row">
            <div>
              <p className="label m-0">Recommendation only</p>
              <p>Emberline suggests a model for the task but never changes your current model. Turn this off only together with automatic selection below.</p>
            </div>
            <button type="button" className="toggle" data-on={settings.orchestrationRecommendationOnly} aria-pressed={settings.orchestrationRecommendationOnly} aria-label="Toggle recommendation-only mode" onClick={() => update({ orchestrationRecommendationOnly: !settings.orchestrationRecommendationOnly })} />
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Automatic model selection</p>
              <p>Opt-in. When on, Emberline picks the recommended model before a request and explains why. It never switches mid-response and never changes a local model to a hosted one automatically.</p>
            </div>
            <button type="button" className="toggle" data-on={settings.orchestrationAutomaticSelection} aria-pressed={settings.orchestrationAutomaticSelection} aria-label="Toggle automatic model selection" onClick={() => update({ orchestrationAutomaticSelection: !settings.orchestrationAutomaticSelection })} />
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Preferred execution mode</p>
              <p>Privacy-first prefers models that run in this browser.</p>
            </div>
            <div className="chip-row !mt-0">
              {(['balanced', 'local-only', 'hosted', 'privacy-first'] as const).map((value) => (
                <button key={value} type="button" className="chip capitalize" data-active={settings.orchestrationExecutionPreference === value} onClick={() => update({ orchestrationExecutionPreference: value })}>{value === 'local-only' ? 'Local-only' : value}</button>
              ))}
            </div>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Local-only mode</p>
              <p>Recommend only models already installed in this browser. Nothing leaves the device.</p>
            </div>
            <button type="button" className="toggle" data-on={settings.orchestrationExecutionPreference === 'local-only'} aria-pressed={settings.orchestrationExecutionPreference === 'local-only'} aria-label="Toggle local-only mode" onClick={() => update({ orchestrationExecutionPreference: settings.orchestrationExecutionPreference === 'local-only' ? 'balanced' : 'local-only' })} />
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Cost preference</p>
              <p>Lowest known cost uses declared pricing only. Unknown price is never treated as free, and no paid call is made to produce a recommendation.</p>
            </div>
            <div className="chip-row !mt-0">
              {(['balanced', 'lowest', 'fastest', 'local-only', 'hosted preferred', 'manual'] as const).map((value) => (
                <button key={value} type="button" className="chip capitalize" data-active={settings.orchestrationCostPreference === value} onClick={() => update({ orchestrationCostPreference: value })}>{value}</button>
              ))}
            </div>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Default task</p>
              <p>The task Emberline starts with in the Model intelligence panel. You can change it per conversation.</p>
            </div>
            <div className="chip-row !mt-0">
              {TASK_OPTIONS.map((option) => (
                <button key={option.id} type="button" className="chip" data-active={settings.orchestrationDefaultTask === option.id} title={option.description} onClick={() => update({ orchestrationDefaultTask: option.id as TaskId })}>{option.label}</button>
              ))}
            </div>
          </div>
          <div className="settings-row">
            <div>
              <p className="label m-0">Manual selection preference</p>
              <p>When on, a model you picked by hand is never replaced by automatic selection. Provider fallback for a failed request is unchanged and still labelled.</p>
            </div>
            <button type="button" className="toggle" data-on={settings.orchestrationManualOverride} aria-pressed={settings.orchestrationManualOverride} aria-label="Toggle manual selection preference" onClick={() => update({ orchestrationManualOverride: !settings.orchestrationManualOverride })} />
          </div>
        </section>

        <section className="settings-section" aria-labelledby="about-title">
          <h2 id="about-title">About and privacy</h2>
          <p className="mt-2 text-[0.8rem] leading-relaxed text-[var(--muted)]">
            {brand.name} is an independent AI workspace. Free-tier model providers may use submitted content
            to improve their products. Read the{' '}
            <Link href="/privacy" className="text-[var(--apricot)] underline">
              privacy and third-party notice
            </Link>{' '}
            before you share sensitive material.
          </p>
          <div className="settings-row mt-2">
            <span className="label">Application version</span>
            <span className="text-xs text-[var(--muted)]">{config?.version ?? '1.0.0'}</span>
          </div>
          <div className="settings-row">
            <span className="label">API service</span>
            <span className="text-xs text-[var(--muted)]">{config?.app_name ?? 'Emberline API'}</span>
          </div>
        </section>
      </main>

      <Dialog open={authOpen} title={mode === 'signin' ? 'Sign in' : 'Create an account'} onClose={() => setAuthOpen(false)}>
        <form onSubmit={(event) => void submit(event)}>
          <div className="field">
            <label htmlFor="settings-email">Email</label>
            <input id="settings-email" type="email" className="input" value={email} onChange={(event) => setEmail(event.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="settings-password">Password</label>
            <input
              id="settings-password"
              type="password"
              className="input"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              minLength={6}
              required
            />
          </div>
          {message ? <p className="mt-3 text-xs text-[#f0b4a6]">{message}</p> : null}
          <button type="submit" className="btn-primary mt-4 w-full" disabled={busy}>
            {busy ? 'Working…' : mode === 'signin' ? 'Sign in' : 'Create account'}
          </button>
        </form>
        <button
          type="button"
          className="mt-3 w-full text-center text-[0.72rem] text-[var(--muted)] underline"
          onClick={() => setMode(mode === 'signin' ? 'signup' : 'signin')}
        >
          {mode === 'signin' ? 'Need an account? Sign up' : 'Already have an account? Sign in'}
        </button>
      </Dialog>
    </div>
  );
}
