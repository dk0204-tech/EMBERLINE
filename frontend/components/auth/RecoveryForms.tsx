'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { KeyRound, Mail } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { validateEmail, validatePassword } from '@/lib/auth/errors';
import { AuthNotice, AuthUnavailable, PasswordField } from './AuthBits';

export function ForgotPasswordForm() {
  const { enabled, sendPasswordReset } = useAuth();
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  if (!enabled) return <AuthUnavailable />;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const emailError = validateEmail(email);
    if (emailError) {
      setFieldError(emailError);
      return;
    }
    setFieldError(null);
    setBusy(true);
    setError(null);
    const origin = typeof window !== 'undefined' ? window.location.origin : '';
    const result = await sendPasswordReset(
      email,
      `${origin}/auth/callback?next=${encodeURIComponent('/reset-password')}`,
    );
    setBusy(false);
    if (result.error) {
      setError(result.error);
      return;
    }
    setSent(true);
  };

  return (
    <div className="auth-panel">
      <div className="auth-panel-head">
        <span className="auth-kicker">Account recovery</span>
        <h2>Reset your password</h2>
        <p>Enter your account email and Emberline will request a secure reset link from Supabase.</p>
      </div>

      {sent ? (
        <>
          <AuthNotice kind="success">
            {`If an account exists for ${email.trim()}, a password reset link is on its way. The link is time-limited and can be used once.`}
          </AuthNotice>
          <div className="auth-form" style={{ marginTop: '1.2rem' }}>
            <Link href="/sign-in" className="auth-submit" style={{ textDecoration: 'none' }}>
              Back to sign in
            </Link>
            <button type="button" className="auth-submit secondary" onClick={() => setSent(false)}>
              Use a different email
            </button>
          </div>
        </>
      ) : (
        <>
          {error ? (
            <div style={{ marginBottom: '1rem' }}>
              <AuthNotice>{error}</AuthNotice>
            </div>
          ) : null}
          <form className="auth-form" onSubmit={submit} noValidate>
            <div className="auth-field">
              <div className="auth-field-head">
                <label htmlFor="forgot-email">Email address</label>
              </div>
              <div className="auth-input-wrap">
                <Mail size={15} aria-hidden="true" />
                <input
                  id="forgot-email"
                  name="email"
                  type="email"
                  className="auth-input has-icon"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  onBlur={() => setFieldError(null)}
                  placeholder="you@example.com"
                  autoComplete="email"
                  inputMode="email"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  disabled={busy}
                  aria-invalid={fieldError ? 'true' : undefined}
                  aria-describedby={fieldError ? 'forgot-email-error' : undefined}
                />
              </div>
              {fieldError ? (
                <span className="auth-field-error" id="forgot-email-error" role="alert">
                  {fieldError}
                </span>
              ) : null}
            </div>
            <button type="submit" className="auth-submit" disabled={busy}>
              {busy ? 'Sending reset link…' : 'Send reset link'}
            </button>
          </form>
          <div className="auth-footer-note">
            <span>Remembered your password?</span>
            <Link href="/sign-in" className="auth-link">
              Sign in
            </Link>
          </div>
        </>
      )}
      <p className="auth-micro">
        For privacy, the response does not reveal whether an account exists for the address.
      </p>
    </div>
  );
}

export function ResetPasswordForm() {
  const router = useRouter();
  const { enabled, ready, user, updatePassword } = useAuth();
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<{ password?: string; confirm?: string }>({});
  const [done, setDone] = useState(false);

  if (!enabled) return <AuthUnavailable />;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const passwordError = validatePassword(password, true);
    const confirmError = confirm !== password ? 'Passwords do not match.' : undefined;
    if (passwordError || confirmError) {
      setFieldErrors({ password: passwordError ?? undefined, confirm: confirmError });
      return;
    }
    setFieldErrors({});
    setBusy(true);
    setError(null);
    const result = await updatePassword(password);
    setBusy(false);
    if (result.error) {
      setError(result.error);
      return;
    }
    setDone(true);
    setPassword('');
    setConfirm('');
  };

  if (!ready) {
    return (
      <div className="auth-panel auth-center">
        <span className="spinner" aria-label="Checking reset session" />
      </div>
    );
  }

  if (!user) {
    return (
      <div className="auth-panel">
        <div className="auth-panel-head">
          <span className="auth-kicker">Account recovery</span>
          <h2>Reset link required</h2>
          <p>
            This page needs a valid recovery session from your email link. The link may have
            expired, or it was opened in a different browser.
          </p>
        </div>
        <AuthNotice>No active recovery session was found.</AuthNotice>
        <div className="auth-form" style={{ marginTop: '1.2rem' }}>
          <Link href="/forgot-password" className="auth-submit" style={{ textDecoration: 'none' }}>
            Request a new reset link
          </Link>
          <Link href="/sign-in" className="auth-submit secondary" style={{ textDecoration: 'none' }}>
            Back to sign in
          </Link>
        </div>
      </div>
    );
  }

  if (done) {
    return (
      <div className="auth-panel auth-center">
        <div className="auth-center-icon" aria-hidden="true">
          <KeyRound size={22} />
        </div>
        <div className="auth-panel-head">
          <span className="auth-kicker">Password updated</span>
          <h2>You are ready to continue</h2>
          <p>Your new password is active. Your current session remains signed in.</p>
        </div>
        <button
          type="button"
          className="auth-submit"
          onClick={() => {
            router.replace('/home');
            router.refresh();
          }}
        >
          Continue to workspace
        </button>
      </div>
    );
  }

  return (
    <div className="auth-panel">
      <div className="auth-panel-head">
        <span className="auth-kicker">Account recovery</span>
        <h2>Choose a new password</h2>
        <p>Signed in as {user.email}. Pick a strong password you do not use elsewhere.</p>
      </div>
      {error ? (
        <div style={{ marginBottom: '1rem' }}>
          <AuthNotice>{error}</AuthNotice>
        </div>
      ) : null}
      <form className="auth-form" onSubmit={submit} noValidate>
        <PasswordField
          id="reset-password"
          label="New password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          placeholder="At least 8 characters"
          hint="8+ characters with a letter and a number"
          error={fieldErrors.password}
          disabled={busy}
        />
        <PasswordField
          id="reset-confirm"
          label="Confirm new password"
          value={confirm}
          onChange={setConfirm}
          autoComplete="new-password"
          placeholder="Repeat the new password"
          error={fieldErrors.confirm}
          disabled={busy}
        />
        <button type="submit" className="auth-submit" disabled={busy}>
          {busy ? 'Updating password…' : 'Update password'}
        </button>
      </form>
    </div>
  );
}

export function VerifyEmailPanel({ status }: { status?: string }) {
  const { enabled, user, ready, resendVerification } = useAuth();
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  if (!enabled) return <AuthUnavailable />;

  const verified = status === 'verified' || Boolean(ready && user && status !== 'error');
  const failed = status === 'error';

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const emailError = validateEmail(email);
    if (emailError) {
      setFieldError(emailError);
      return;
    }
    setFieldError(null);
    setBusy(true);
    setError(null);
    setMessage(null);
    const origin = typeof window !== 'undefined' ? window.location.origin : '';
    const result = await resendVerification(
      email,
      `${origin}/auth/callback?next=${encodeURIComponent('/onboarding')}`,
    );
    setBusy(false);
    if (result.error) {
      setError(result.error);
      return;
    }
    setMessage(result.message || 'A new confirmation email was sent.');
  };

  return (
    <div className="auth-panel">
      <div className="auth-panel-head">
        <span className="auth-kicker">Email verification</span>
        <h2>{verified ? 'Email confirmed' : failed ? 'Confirmation link problem' : 'Verify your email'}</h2>
        <p>
          {verified
            ? 'Your address is confirmed. Continue to your workspace or finish onboarding if you are new.'
            : failed
              ? 'The confirmation link is invalid or has expired. Request a fresh one below.'
              : 'Open the confirmation link sent to your inbox. After confirmation you can continue to Emberline.'}
        </p>
      </div>

      {verified ? (
        <div className="auth-form">
          <Link href="/onboarding" className="auth-submit" style={{ textDecoration: 'none' }}>
            Continue to onboarding
          </Link>
          <Link href="/home" className="auth-submit secondary" style={{ textDecoration: 'none' }}>
            Go to workspace
          </Link>
        </div>
      ) : (
        <>
          {failed ? <AuthNotice>The confirmation link could not be verified.</AuthNotice> : null}
          {error ? (
            <div style={{ marginTop: failed ? '0.75rem' : 0, marginBottom: '1rem' }}>
              <AuthNotice>{error}</AuthNotice>
            </div>
          ) : null}
          {message ? (
            <div style={{ marginBottom: '1rem' }}>
              <AuthNotice kind="success">{message}</AuthNotice>
            </div>
          ) : null}
          <form className="auth-form" onSubmit={submit} noValidate>
            <div className="auth-field">
              <div className="auth-field-head">
                <label htmlFor="verify-email">Account email</label>
              </div>
              <div className="auth-input-wrap">
                <Mail size={15} aria-hidden="true" />
                <input
                  id="verify-email"
                  name="email"
                  type="email"
                  className="auth-input has-icon"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="you@example.com"
                  autoComplete="email"
                  inputMode="email"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  disabled={busy}
                  aria-invalid={fieldError ? 'true' : undefined}
                  aria-describedby={fieldError ? 'verify-email-error' : undefined}
                />
              </div>
              {fieldError ? (
                <span className="auth-field-error" id="verify-email-error" role="alert">
                  {fieldError}
                </span>
              ) : null}
            </div>
            <button type="submit" className="auth-submit" disabled={busy}>
              {busy ? 'Sending…' : 'Resend confirmation email'}
            </button>
          </form>
          <div className="auth-footer-note">
            <span>Already confirmed?</span>
            <Link href="/sign-in" className="auth-link">
              Sign in
            </Link>
          </div>
        </>
      )}
      <p className="auth-micro">
        Resend requests are subject to Supabase Auth rate limits to prevent abuse.
      </p>
    </div>
  );
}
