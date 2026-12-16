'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Eye, EyeOff, Github, Lock } from 'lucide-react';
import { configuredOAuthProviders, OAUTH_LABELS, type OAuthProvider } from '@/lib/auth/oauth';
import { friendlyAuthError } from '@/lib/auth/errors';
import { useAuth } from '@/hooks/useAuth';

export function AuthNotice({
  kind = 'error',
  children,
}: {
  kind?: 'error' | 'success';
  children: React.ReactNode;
}) {
  return (
    <div className={`auth-alert ${kind === 'success' ? 'ok' : ''}`} role={kind === 'error' ? 'alert' : 'status'}>
      {children}
    </div>
  );
}

export function PasswordField({
  id,
  label,
  value,
  onChange,
  autoComplete,
  placeholder,
  error,
  hint,
  onBlur,
  disabled,
  showLabel = 'Show password',
  hideLabel = 'Hide password',
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete: string;
  placeholder?: string;
  error?: string | null;
  hint?: string;
  onBlur?: () => void;
  disabled?: boolean;
  showLabel?: string;
  hideLabel?: string;
}) {
  const [visible, setVisible] = useState(false);
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <div className="auth-field">
      <div className="auth-field-head">
        <label htmlFor={id}>{label}</label>
        {hint ? (
          <span className="auth-hint" id={`${id}-hint`}>
            {hint}
          </span>
        ) : null}
      </div>
      <div className="auth-input-wrap">
        <Lock size={15} aria-hidden="true" />
        <input
          id={id}
          name={id}
          type={visible ? 'text' : 'password'}
          className="auth-input has-icon has-action"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onBlur={onBlur}
          placeholder={placeholder}
          autoComplete={autoComplete}
          autoCapitalize="none"
          spellCheck={false}
          required
          disabled={disabled}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={describedBy}
        />
        <button
          type="button"
          className="auth-eye"
          onClick={() => setVisible((current) => !current)}
          aria-label={visible ? hideLabel : showLabel}
          aria-pressed={visible}
          title={visible ? hideLabel : showLabel}
          tabIndex={-1}
        >
          {visible ? <EyeOff size={15} aria-hidden="true" /> : <Eye size={15} aria-hidden="true" />}
        </button>
      </div>
      {error ? (
        <span className="auth-field-error" id={`${id}-error`} role="alert">
          {error}
        </span>
      ) : null}
    </div>
  );
}

export function OAuthButtons({
  next,
  disabled,
  onError,
}: {
  next: string;
  disabled?: boolean;
  onError: (message: string) => void;
}) {
  const { signInWithOAuth } = useAuth();
  const providers = configuredOAuthProviders();
  const [busy, setBusy] = useState<OAuthProvider | null>(null);
  if (providers.length === 0) return null;

  const start = async (provider: OAuthProvider) => {
    if (busy) return;
    setBusy(provider);
    onError('');
    const redirectTo = `${window.location.origin}/auth/callback?next=${encodeURIComponent(next)}`;
    const result = await signInWithOAuth(provider, redirectTo);
    if (result.error) {
      onError(result.error);
      setBusy(null);
    }
  };

  return (
    <>
      <div className="auth-divider">or</div>
      <div className="auth-oauth">
        {providers.map((provider) => (
          <button
            key={provider}
            type="button"
            className="auth-oauth-btn"
            onClick={() => void start(provider)}
            disabled={disabled || busy !== null}
          >
            {provider === 'github' ? (
              <Github size={16} aria-hidden="true" />
            ) : (
              <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
                <path
                  fill="currentColor"
                  d="M21.6 12.23c0-.71-.06-1.4-.18-2.06H12v3.9h5.38a4.6 4.6 0 0 1-2 3.02v2.5h3.23c1.9-1.74 2.99-4.3 2.99-7.36Z"
                />
                <path
                  fill="currentColor"
                  opacity=".72"
                  d="M12 22c2.7 0 4.97-.9 6.62-2.42l-3.23-2.5c-.9.6-2.04.96-3.39.96-2.6 0-4.81-1.76-5.6-4.12H3.07v2.58A10 10 0 0 0 12 22Z"
                />
                <path
                  fill="currentColor"
                  opacity=".5"
                  d="M6.4 13.92a6 6 0 0 1 0-3.84V7.5H3.07a10 10 0 0 0 0 9l3.33-2.58Z"
                />
                <path
                  fill="currentColor"
                  opacity=".85"
                  d="M12 5.96c1.47 0 2.79.5 3.83 1.5l2.87-2.87A9.6 9.6 0 0 0 12 2a10 10 0 0 0-8.93 5.5L6.4 10.08C7.19 7.72 9.4 5.96 12 5.96Z"
                />
              </svg>
            )}
            {busy === provider ? 'Opening provider…' : OAUTH_LABELS[provider]}
          </button>
        ))}
      </div>
    </>
  );
}

export function AuthUnavailable() {
  return (
    <div className="auth-panel">
      <div className="auth-panel-head">
        <span className="auth-kicker">Accounts</span>
        <h2>Authentication is not configured</h2>
        <p>
          This deployment does not have Supabase public credentials set, so account sign-in cannot
          run here. Nothing was faked or simulated.
        </p>
      </div>
      <AuthNotice>
        Set <code>NEXT_PUBLIC_SUPABASE_URL</code> and <code>NEXT_PUBLIC_SUPABASE_ANON_KEY</code> in
        the frontend environment to enable real accounts. Guests can still use chat, Image Studio
        and Audio without an account.
      </AuthNotice>
      <div className="auth-form" style={{ marginTop: '1.4rem' }}>
        <Link href="/chat" className="auth-submit" style={{ textDecoration: 'none' }}>
          Continue to guest chat
        </Link>
        <Link href="/" className="auth-submit secondary" style={{ textDecoration: 'none' }}>
          Back to home
        </Link>
      </div>
      <p className="auth-micro">
        No credentials are stored in the browser bundle except the Supabase anon key, which is
        designed to be public and protected by Row Level Security.
      </p>
    </div>
  );
}

export function useAuthErrorHandler() {
  const [error, setError] = useState<string | null>(null);
  return {
    error,
    setError,
    showError: (raw: unknown) => setError(friendlyAuthError(raw as Error)),
    clearError: () => setError(null),
  };
}
