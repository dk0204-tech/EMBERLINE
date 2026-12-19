'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Download, KeyRound, LogOut, RefreshCw, Save, ShieldCheck, Trash2 } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { useSettings } from '@/hooks/useSettings';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDateTime, initials } from '@/lib/phase11-format';
import type { ProfileResponse } from '@/lib/phase11';
import type { ModelInfo } from '@/lib/types';

export function AccountPanel() {
  const router = useRouter();
  const { user, token, ready, refreshSession, signOut } = useAuth();
  const { settings, update } = useSettings();
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [displayName, setDisplayName] = useState('');
  const [workspaceName, setWorkspaceName] = useState('');
  const [mode, setMode] = useState<'fast' | 'balanced' | 'deep'>('balanced');
  const [model, setModel] = useState('');
  const [theme, setTheme] = useState<'dark' | 'light'>('dark');
  const [memoryEnabled, setMemoryEnabled] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteMessage, setDeleteMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let active = true;
    phase11Api
      .profile(token)
      .then((data) => {
        if (!active) return;
        setProfile(data);
        setDisplayName(data.profile.display_name || '');
        setWorkspaceName(data.workspace.name);
        setMode(data.preferences.default_response_mode || 'balanced');
        setModel(data.preferences.default_model || '');
        setTheme(data.preferences.theme || 'dark');
        setMemoryEnabled(Boolean(data.preferences.memory_enabled));
      })
      .catch((err) => {
        if (active) setError(errorMessage(err));
      });
    api
      .models()
      .then((data) => {
        if (active) setModels(data.models.filter((item) => item.execution_mode !== 'local'));
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [token]);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || busy) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await phase11Api.updateProfile(token, {
        display_name: displayName.trim() || null,
        workspace_name: workspaceName.trim() || 'Personal workspace',
        preferences: {
          theme,
          default_response_mode: mode,
          default_model: model || null,
          memory_enabled: memoryEnabled,
        },
      });
      setProfile(updated);
      update({ theme });
      setMessage('Account preferences saved.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const exportData = async () => {
    if (!token) return;
    setError(null);
    setMessage(null);
    try {
      const blob = await phase11Api.exportAccount(token);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'emberline-account-export.tar.gz';
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const deleteAccount = async () => {
    if (!token || !deleteConfirm) return;
    setDeleteBusy(true);
    setDeleteMessage(null);
    try {
      const result = await phase11Api.deleteAccount(token);
      if (result.status === 'completed') {
        await signOut();
        router.replace('/sign-in?signed_out=1');
        router.refresh();
      } else {
        setDeleteMessage(`Deletion is ${result.status}. Some cleanup is still pending; try again shortly.`);
      }
    } catch (err) {
      setDeleteMessage(errorMessage(err));
    } finally {
      setDeleteBusy(false);
    }
  };

  const handleSignOut = async () => {
    await signOut();
    router.replace('/sign-in?signed_out=1');
    router.refresh();
  };

  const refresh = async () => {
    setMessage(null);
    setError(null);
    const ok = await refreshSession();
    if (ok) {
      setMessage('Session refreshed.');
      router.refresh();
    } else {
      setError('The session could not be refreshed. Sign in again.');
    }
  };

  if (!ready) {
    return (
      <div className="ws-content">
        <div className="ws-card" aria-busy="true"><p className="ws-muted">Loading account…</p></div>
      </div>
    );
  }

  const email = user?.email || profile?.profile.email || '';
  const name = displayName || email.split('@')[0] || 'Account';

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">Account</span>
          <h1>Profile and preferences</h1>
          <p>Manage how Emberline addresses you, remembers preferences and protects your session.</p>
        </div>
        <div className="ws-row">
          <span className="ws-avatar" aria-hidden="true">{initials(name)}</span>
          <span className="ws-badge"><ShieldCheck size={11} /> Signed in</span>
        </div>
      </div>

      <div className="ws-grid sidebar">
        <div className="ws-grid" style={{ gap: '1rem' }}>
          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Profile</h2>
            </div>
            <form className="ws-form-stack" onSubmit={save}>
              <div className="ws-field">
                <label htmlFor="account-name">Display name</label>
                <input
                  id="account-name"
                  className="ws-input"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value.slice(0, 80))}
                  placeholder="Your display name"
                  autoComplete="nickname"
                />
              </div>
              <div className="ws-field">
                <label htmlFor="account-workspace">Workspace name</label>
                <input
                  id="account-workspace"
                  className="ws-input"
                  value={workspaceName}
                  onChange={(event) => setWorkspaceName(event.target.value.slice(0, 80))}
                  placeholder="Personal workspace"
                  maxLength={120}
                />
              </div>
              <div className="ws-field">
                <label htmlFor="account-email">Email</label>
                <input id="account-email" className="ws-input" value={email} readOnly disabled />
                <span className="hint">Email changes are handled by Supabase Auth, not this form.</span>
              </div>

              <div className="ws-field">
                <label htmlFor="account-mode">Default response mode</label>
                <select
                  id="account-mode"
                  className="ws-select"
                  value={mode}
                  onChange={(event) => setMode(event.target.value as 'fast' | 'balanced' | 'deep')}
                >
                  <option value="fast">Fast</option>
                  <option value="balanced">Balanced</option>
                  <option value="deep">Deep</option>
                </select>
              </div>

              <div className="ws-field">
                <label htmlFor="account-model">Default model</label>
                <select
                  id="account-model"
                  className="ws-select"
                  value={model}
                  onChange={(event) => setModel(event.target.value)}
                >
                  <option value="">Server default (recommended)</option>
                  {model && !models.some((item) => item.id === model) ? (
                    <option value={model}>{model} (current)</option>
                  ) : null}
                  {models.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                      {item.identity ? ` · ${item.identity}` : ''}
                    </option>
                  ))}
                </select>
                <span className="hint">Manual model selection in chat always overrides this default.</span>
              </div>

              <div className="ws-field">
                <label htmlFor="account-theme">Theme</label>
                <select
                  id="account-theme"
                  className="ws-select"
                  value={theme}
                  onChange={(event) => {
                    const value = event.target.value as 'dark' | 'light';
                    setTheme(value);
                    update({ theme: value });
                  }}
                >
                  <option value="dark">Dark graphite</option>
                  <option value="light">Light ember</option>
                </select>
              </div>

              <div className="ws-row between" style={{ borderTop: '1px solid var(--hairline-soft)', paddingTop: '0.85rem' }}>
                <div>
                  <strong style={{ fontSize: '0.8rem' }}>User-controlled memory</strong>
                  <p className="ws-muted">
                    When enabled, explicit saved memory notes are included in chat. Memory is never
                    used as training data. Manage entries in{' '}
                    <Link href="/memory" className="ws-link">Memory</Link>.
                  </p>
                </div>
                <button
                  type="button"
                  className="toggle"
                  data-on={memoryEnabled}
                  aria-pressed={memoryEnabled}
                  aria-label="Toggle memory"
                  onClick={() => setMemoryEnabled((value) => !value)}
                />
              </div>

              {error ? <div className="ws-error" role="alert">{error}</div> : null}
              {message ? <div className="ws-ok" role="status">{message}</div> : null}
              <div className="ws-row">
                <button type="submit" className="ws-btn primary" disabled={busy || !token}>
                  <Save size={13} /> {busy ? 'Saving…' : 'Save preferences'}
                </button>
              </div>
            </form>
          </section>

          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Account security</h2>
            </div>
            <dl className="ws-kv">
              <dt>Authentication</dt>
              <dd>Supabase Auth (cookie-based SSR session)</dd>
              <dt>Email</dt>
              <dd>{email || 'Unavailable'}</dd>
              <dt>Account created</dt>
              <dd>{formatDateTime(user?.created_at)}</dd>
              <dt>Last sign-in</dt>
              <dd>{formatDateTime(user?.last_sign_in_at)}</dd>
              <dt>User ID</dt>
              <dd className="ws-mono">{user?.id || 'Unavailable'}</dd>
            </dl>
            <div className="ws-row" style={{ marginTop: '1rem' }}>
              <Link href="/forgot-password" className="ws-btn" style={{ textDecoration: 'none' }}>
                <KeyRound size={13} /> Send password reset email
              </Link>
              <button type="button" className="ws-btn" onClick={() => void refresh()}>
                <RefreshCw size={13} /> Refresh session
              </button>
              <button type="button" className="ws-btn danger" onClick={() => void handleSignOut()}>
                <LogOut size={13} /> Sign out
              </button>
            </div>
            <p className="ws-faint" style={{ marginTop: '0.75rem' }}>
              Emberline never stores your password and does not display provider API keys here.
            </p>
          </section>
        </div>

        <div className="ws-grid" style={{ gap: '1rem' }}>
          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Your data</h2>
            </div>
            <p className="ws-muted">
              Export includes your profile, workspace, projects, prompts, memory entries,
              conversations, documents, images and recorded usage. Deleting your account removes
              account data through the existing deletion workflow.
            </p>
            <div className="ws-row" style={{ marginTop: '1rem' }}>
              <button type="button" className="ws-btn" onClick={() => void exportData()} disabled={!token}>
                <Download size={13} /> Export account data
              </button>
              <button type="button" className="ws-btn danger" onClick={() => { setDeleteOpen(true); setDeleteConfirm(false); setDeleteMessage(null); }}>
                <Trash2 size={13} /> Delete account…
              </button>
            </div>
            {deleteOpen ? (
              <div className="ws-card" style={{ marginTop: '1rem', borderColor: 'rgba(232,128,106,0.35)' }}>
                <strong style={{ fontSize: '0.82rem' }}>Delete account and all associated data?</strong>
                <p className="ws-muted" style={{ marginTop: '0.35rem' }}>
                  This removes your conversations, documents, images, projects, prompts, memory and
                  Forge records. It cannot be undone.
                </p>
                {deleteMessage ? <div className="ws-error" style={{ marginTop: '0.6rem' }}>{deleteMessage}</div> : null}
                <label className="auth-check" style={{ marginTop: '0.7rem', color: 'var(--muted)' }}>
                  <input
                    type="checkbox"
                    checked={deleteConfirm}
                    onChange={(event) => setDeleteConfirm(event.target.checked)}
                  />
                  I understand this permanently deletes my account data.
                </label>
                <div className="ws-row" style={{ marginTop: '0.8rem' }}>
                  <button
                    type="button"
                    className="ws-btn danger"
                    disabled={!deleteConfirm || deleteBusy}
                    onClick={() => void deleteAccount()}
                  >
                    {deleteBusy ? 'Deleting…' : 'Delete account permanently'}
                  </button>
                  <button type="button" className="ws-btn" onClick={() => setDeleteOpen(false)}>
                    Cancel
                  </button>
                </div>
              </div>
            ) : null}
          </section>

          <section className="ws-card">
            <div className="ws-card-head">
              <h2>Current preferences</h2>
              <span className="ws-badge">{settings.theme === 'dark' ? 'Dark graphite' : 'Light ember'}</span>
            </div>
            <p className="ws-muted">
              Local display preferences: response mode <strong>{settings.responseMode}</strong>, length{' '}
              <strong>{settings.responseLength}</strong>. Server account preferences are loaded from
              your profile record above.
            </p>
            <p className="ws-faint" style={{ marginTop: '0.6rem' }}>
              Guest history in this browser stays local and is not uploaded by opening Account.
            </p>
          </section>
        </div>
      </div>
    </div>
  );
}
