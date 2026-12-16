'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Mail } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { sanitizeRedirect } from '@/lib/auth/redirect';
import { friendlyAuthError, validateEmail, validatePassword } from '@/lib/auth/errors';
import { AuthNotice, AuthUnavailable, OAuthButtons, PasswordField } from './AuthBits';

export function SignInForm({
  next,
  initialError,
  signedOut,
}: {
  next: string;
  initialError?: string;
  signedOut?: boolean;
}) {
  const router = useRouter();
  const { enabled, signIn } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(initialError ?? null);
  const [fieldErrors, setFieldErrors] = useState<{ email?: string; password?: string }>({});
  const safeNext = sanitizeRedirect(next, '/home');

  if (!enabled) return <AuthUnavailable />;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const emailError = validateEmail(email);
    const passwordError = validatePassword(password);
    if (emailError || passwordError) {
      setFieldErrors({ email: emailError ?? undefined, password: passwordError ?? undefined });
      return;
    }
    setFieldErrors({});
    setBusy(true);
    setError(null);
    const result = await signIn(email, password);
    if (result.error) {
      setError(result.error);
      setBusy(false);
      return;
    }
    // Session is confirmed by Supabase before this point. Keep busy until navigation.
    router.replace(safeNext);
    router.refresh();
  };

  return (
    <div className="auth-panel">
      <div className="auth-panel-head">
        <span className="auth-kicker">Welcome back</span>
        <h2>Sign in to Emberline</h2>
        <p>Your workspace, projects and models stay exactly where you left them.</p>
      </div>

      {signedOut ? <AuthNotice kind="success">You have been signed out.</AuthNotice> : null}
      {error ? (
        <div style={{ marginTop: signedOut ? '0.75rem' : 0, marginBottom: '1rem' }}>
          <AuthNotice>{error}</AuthNotice>
        </div>
      ) : null}

      <form className="auth-form" onSubmit={submit} noValidate>
        <div className="auth-field">
          <div className="auth-field-head">
            <label htmlFor="signin-email">Email address</label>
          </div>
          <div className="auth-input-wrap">
            <Mail size={15} aria-hidden="true" />
            <input
              id="signin-email"
              name="email"
              type="email"
              className="auth-input has-icon"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              onBlur={() => setFieldErrors((current) => ({ ...current, email: undefined }))}
              placeholder="you@example.com"
              autoComplete="email"
              inputMode="email"
              autoCapitalize="none"
              spellCheck={false}
              required
              disabled={busy}
              aria-invalid={fieldErrors.email ? 'true' : undefined}
              aria-describedby={fieldErrors.email ? 'signin-email-error' : undefined}
            />
          </div>
          {fieldErrors.email ? (
            <span className="auth-field-error" id="signin-email-error" role="alert">
              {fieldErrors.email}
            </span>
          ) : null}
        </div>

        <PasswordField
          id="signin-password"
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
          placeholder="Your password"
          error={fieldErrors.password}
          disabled={busy}
        />

        <div className="auth-row-between">
          <label className="auth-check">
            <input type="checkbox" name="remember" defaultChecked />
            Keep me signed in on this device
          </label>
          <Link
            href={`/forgot-password${safeNext !== '/home' ? `?next=${encodeURIComponent(safeNext)}` : ''}`}
            className="auth-link"
          >
            Forgot password?
          </Link>
        </div>

        <button type="submit" className="auth-submit" disabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>

      <div style={{ marginTop: '1.1rem', display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
        <OAuthButtons next={safeNext} disabled={busy} onError={(message) => setError(message || null)} />
      </div>

      <div className="auth-footer-note">
        <span>New to Emberline?</span>
        <Link href="/sign-up" className="auth-link">
          Create an account
        </Link>
      </div>
      <p className="auth-micro">
        Protected by Supabase Auth. Emberline never stores your password and does not log session
        secrets.
      </p>
    </div>
  );
}

export function normalizeAuthErrorCode(code: string | undefined): string | undefined {
  if (!code) return undefined;
  return friendlyAuthError({ code });
}
