import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SignInForm } from '@/components/auth/SignInForm';
import { friendlyAuthError, validateEmail, validatePassword } from '@/lib/auth/errors';
import { configuredOAuthProviders } from '@/lib/auth/oauth';
import { isProtectedPath, sanitizeRedirect } from '@/lib/auth/redirect';

const routerReplace = vi.hoisted(() => vi.fn());
const routerRefresh = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace: routerReplace, refresh: routerRefresh, push: vi.fn() }),
}));

const authMock = vi.hoisted(() => ({
  enabled: true,
  signIn: vi.fn(),
  signUp: vi.fn(),
  signInWithOAuth: vi.fn(),
  sendPasswordReset: vi.fn(),
  updatePassword: vi.fn(),
  resendVerification: vi.fn(),
  refreshSession: vi.fn(),
  signOut: vi.fn(),
  user: null,
  token: null,
  ready: true,
}));
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => authMock }));

describe('auth redirect allowlist', () => {
  it('keeps safe internal redirects with query and hash', () => {
    expect(sanitizeRedirect('/home')).toBe('/home');
    expect(sanitizeRedirect('/projects/abc?tab=docs#top')).toBe('/projects/abc?tab=docs#top');
    expect(sanitizeRedirect('/prompts?prompt=1', '/home')).toBe('/prompts?prompt=1');
    expect(sanitizeRedirect('/settings')).toBe('/settings');
    expect(sanitizeRedirect('/')).toBe('/');
  });

  it('rejects external, protocol-relative, backslash and control-character redirects', () => {
    for (const bad of [
      'https://evil.example/home',
      'http://evil.example',
      '//evil.example/home',
      '/\\evil.example',
      '/home\\..\\evil',
      'javascript:alert(1)',
      '/home\nSet-Cookie: x=1',
      '/logout',
      '/homepage',
      '',
    ]) {
      expect(sanitizeRedirect(bad, '/home')).toBe('/home');
    }
    expect(sanitizeRedirect(undefined, '/projects')).toBe('/projects');
    expect(sanitizeRedirect(`/${'a'.repeat(600)}`, '/home')).toBe('/home');
    expect(sanitizeRedirect('https://user:pass@emberline.invalid/home', '/home')).toBe('/home');
  });

  it('protects workspace routes but not guest chat or auth pages', () => {
    for (const path of ['/home', '/projects', '/projects/1', '/prompts', '/workflows', '/memory', '/library', '/account', '/forge', '/onboarding']) {
      expect(isProtectedPath(path)).toBe(true);
    }
    for (const path of ['/', '/chat', '/sign-in', '/sign-up', '/libraryx', '/chat/projects']) {
      expect(isProtectedPath(path)).toBe(false);
    }
  });
});

describe('auth error mapping and validation', () => {
  it('maps auth failures to non-disclosing user messages', () => {
    expect(friendlyAuthError({ code: 'invalid_credentials', message: 'Invalid login credentials' })).toBe(
      'Email or password is incorrect.',
    );
    expect(friendlyAuthError({ code: 'email_not_confirmed' })).toContain('Verify your email address');
    expect(friendlyAuthError({ message: 'User already registered' })).toContain('may already exist');
    expect(friendlyAuthError({ code: 'weak_password' })).toContain('stronger password');
    expect(friendlyAuthError({ status: 429 })).toContain('Too many attempts');
    expect(friendlyAuthError({ message: 'Failed to fetch' })).toContain('Cannot reach the authentication service');
    expect(friendlyAuthError({ code: 'otp_expired' })).toContain('invalid or has expired');
    expect(friendlyAuthError({ message: 'internal secrets at /srv/db' })).toBe(
      'We could not complete that request. Try again in a moment.',
    );
  });

  it('validates email and password rules', () => {
    expect(validateEmail('')).toBe('Enter your email address.');
    expect(validateEmail('not-an-email')).toBe('Enter a valid email address.');
    expect(validateEmail('alex@example.com')).toBeNull();
    expect(validatePassword('')).toBe('Enter your password.');
    expect(validatePassword('short', true)).toContain('at least 8 characters');
    expect(validatePassword('onlyletters', true)).toContain('at least one letter and one number');
    expect(validatePassword('letters123', true)).toBeNull();
  });

  it('shows OAuth providers only when explicitly configured', () => {
    vi.stubEnv('NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS', '');
    expect(configuredOAuthProviders()).toEqual([]);
    vi.stubEnv('NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS', 'google');
    expect(configuredOAuthProviders()).toEqual(['google']);
    vi.stubEnv('NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS', 'GitHub, google, github, unsupported');
    expect(configuredOAuthProviders()).toEqual(['github', 'google']);
  });
});

describe('SignInForm', () => {
  beforeEach(() => {
    authMock.enabled = true;
    authMock.signIn.mockReset();
    authMock.signInWithOAuth.mockReset();
    routerReplace.mockReset();
    routerRefresh.mockReset();
    vi.unstubAllEnvs();
    vi.stubEnv('NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS', '');
  });
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('shows an explicit not-configured state and no fake form', () => {
    authMock.enabled = false;
    render(<SignInForm next="/home" />);
    expect(screen.getByRole('heading', { name: 'Authentication is not configured' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Continue with/ })).toBeNull();
    expect(screen.getByRole('link', { name: 'Continue to guest chat' })).toBeTruthy();
  });

  it('validates fields before calling Supabase', async () => {
    render(<SignInForm next="/projects" />);
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'bad' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('Enter a valid email address.')).toBeTruthy();
    expect(authMock.signIn).not.toHaveBeenCalled();
    expect(routerReplace).not.toHaveBeenCalled();
  });

  it('signs in with real Supabase result and redirects only to the safe path', async () => {
    authMock.signIn.mockResolvedValue({});
    render(<SignInForm next="/workflows?tab=runs" />);
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'alex@example.com' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    await waitFor(() => expect(authMock.signIn).toHaveBeenCalledWith('alex@example.com', 'secret123'));
    expect(routerReplace).toHaveBeenCalledWith('/workflows?tab=runs');
    expect(routerRefresh).toHaveBeenCalled();
  });

  it('falls back to /home when next is an external URL and shows failures', async () => {
    authMock.signIn.mockResolvedValue({ error: 'Email or password is incorrect.' });
    render(<SignInForm next="https://evil.example/phish" />);
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'alex@example.com' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'wrongpass' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('Email or password is incorrect.')).toBeTruthy();
    expect(routerReplace).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Sign in' })).not.toBeDisabled();
  });

  it('redirects to safe /home after a successful login with a hostile next value', async () => {
    authMock.signIn.mockResolvedValue({});
    render(<SignInForm next="//evil.example" />);
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'alex@example.com' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    await waitFor(() => expect(routerReplace).toHaveBeenCalledWith('/home'));
  });

  it('renders OAuth buttons only for configured providers and uses the callback allowlist', async () => {
    vi.stubEnv('NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS', 'google');
    authMock.signInWithOAuth.mockResolvedValue({});
    render(<SignInForm next="/forge" />);
    expect(screen.getByRole('button', { name: /Continue with Google/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Continue with GitHub/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Continue with Google/ }));
    await waitFor(() =>
      expect(authMock.signInWithOAuth).toHaveBeenCalledWith(
        'google',
        `${window.location.origin}/auth/callback?next=${encodeURIComponent('/forge')}`,
      ),
    );
  });

  it('shows the signed-out notice when requested', () => {
    render(<SignInForm next="/home" signedOut />);
    expect(screen.getByRole('status').textContent).toContain('You have been signed out.');
  });
});
