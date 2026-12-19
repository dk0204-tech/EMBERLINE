'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Mail, UserRound } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { validateEmail, validatePassword } from '@/lib/auth/errors';
import { AuthNotice, AuthUnavailable, OAuthButtons, PasswordField } from './AuthBits';

export function SignUpForm() {
  const router = useRouter();
  const { enabled, signUp } = useAuth();
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<{
    email?: string;
    password?: string;
    confirm?: string;
  }>({});
  const [awaitingEmail, setAwaitingEmail] = useState(false);

  if (!enabled) return <AuthUnavailable />;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const emailError = validateEmail(email);
    const passwordError = validatePassword(password, true);
    const confirmError = confirm !== password ? 'Passwords do not match.' : undefined;
    if (emailError || passwordError || confirmError) {
      setFieldErrors({
        email: emailError ?? undefined,
        password: passwordError ?? undefined,
        confirm: confirmError,
      });
      return;
    }
    setFieldErrors({});
    setBusy(true);
    setError(null);
    const origin = typeof window !== 'undefined' ? window.location.origin : '';
    const result = await signUp(email, password, {
      emailRedirectTo: `${origin}/auth/callback?next=${encodeURIComponent('/onboarding')}`,
      displayName: displayName.trim() || undefined,
    });
    if (result.error) {
      setError(result.error);
      setBusy(false);
      return;
    }
    if (result.session) {
      router.replace('/onboarding');
      router.refresh();
      return;
    }
    setAwaitingEmail(true);
    setBusy(false);
  };

  if (awaitingEmail) {
    return (
      <div className="auth-panel auth-center">
        <div className="auth-center-icon" aria-hidden="true">
          <Mail size={22} />
        </div>
        <div className="auth-panel-head">
          <span className="auth-kicker">Check your inbox</span>
          <h2>Confirm your email</h2>
          <p>
            We sent a confirmation link to <strong>{email.trim()}</strong>. Open it to verify your
            account and continue to onboarding.
          </p>
        </div>
        <AuthNotice kind="success">
          Email delivery is handled by Supabase. The account is not active until the link is opened.
        </AuthNotice>
        <div className="auth-form" style={{ marginTop: '1.2rem' }}>
          <Link href="/verify-email" className="auth-submit secondary" style={{ textDecoration: 'none' }}>
            Resend confirmation email
          </Link>
          <Link href="/sign-in" className="auth-submit" style={{ textDecoration: 'none' }}>
            Go to sign in
          </Link>
        </div>
        <p className="auth-micro">
          Already confirmed? Sign in and Emberline will take you to your workspace.
        </p>
      </div>
    );
  }

  return (
    <div className="auth-panel">
      <div className="auth-panel-head">
        <span className="auth-kicker">Create your account</span>
        <h2>Enter the workspace</h2>
        <p>A personal workspace, projects, prompts and Forge are included from the first sign-in.</p>
      </div>

      {error ? (
        <div style={{ marginBottom: '1rem' }}>
          <AuthNotice>{error}</AuthNotice>
        </div>
      ) : null}

      <form className="auth-form" onSubmit={submit} noValidate>
        <div className="auth-field">
          <div className="auth-field-head">
            <label htmlFor="signup-name">Display name</label>
            <span className="auth-hint">Optional</span>
          </div>
          <div className="auth-input-wrap">
            <UserRound size={15} aria-hidden="true" />
            <input
              id="signup-name"
              name="name"
              type="text"
              className="auth-input has-icon"
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value.slice(0, 80))}
              placeholder="What should Emberline call you?"
              autoComplete="name"
              disabled={busy}
            />
          </div>
        </div>

        <div className="auth-field">
          <div className="auth-field-head">
            <label htmlFor="signup-email">Email address</label>
          </div>
          <div className="auth-input-wrap">
            <Mail size={15} aria-hidden="true" />
            <input
              id="signup-email"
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
              aria-describedby={fieldErrors.email ? 'signup-email-error' : undefined}
            />
          </div>
          {fieldErrors.email ? (
            <span className="auth-field-error" id="signup-email-error" role="alert">
              {fieldErrors.email}
            </span>
          ) : null}
        </div>

        <PasswordField
          id="signup-password"
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          placeholder="At least 8 characters"
          hint="8+ characters with a letter and a number"
          error={fieldErrors.password}
          disabled={busy}
        />

        <PasswordField
          id="signup-confirm"
          label="Confirm password"
          value={confirm}
          onChange={setConfirm}
          autoComplete="new-password"
          placeholder="Repeat your password"
          error={fieldErrors.confirm}
          disabled={busy}
        />

        <button type="submit" className="auth-submit" disabled={busy}>
          {busy ? 'Creating account…' : 'Create account'}
        </button>
      </form>

      <div style={{ marginTop: '1.1rem', display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
        <OAuthButtons next="/onboarding" disabled={busy} onError={(message) => setError(message || null)} />
      </div>

      <div className="auth-footer-note">
        <span>Already have an account?</span>
        <Link href="/sign-in" className="auth-link">
          Sign in
        </Link>
      </div>
      <p className="auth-micro">
        Passwords are handled only by Supabase Auth. Verification requirements depend on your
        Supabase project settings.
      </p>
    </div>
  );
}
