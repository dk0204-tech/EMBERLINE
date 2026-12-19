// @vitest-environment node
import { NextRequest } from 'next/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const createServerSupabaseMock = vi.hoisted(() => vi.fn());
vi.mock('@/lib/supabase/server', () => ({ createServerSupabase: createServerSupabaseMock }));

import { GET as callback } from '@/app/auth/callback/route';
import { GET as confirm } from '@/app/auth/confirm/route';

function request(path: string) {
  return new NextRequest(new URL(path, 'https://app.example'));
}

function fakeSupabase() {
  const auth = {
    exchangeCodeForSession: vi.fn().mockResolvedValue({ error: null }),
    verifyOtp: vi.fn().mockResolvedValue({ error: null }),
  };
  createServerSupabaseMock.mockResolvedValue({ auth });
  return auth;
}

describe('auth callback route', () => {
  beforeEach(() => {
    createServerSupabaseMock.mockReset();
  });

  it('rejects a non-email OTP type before calling Supabase', async () => {
    const auth = fakeSupabase();
    const response = await callback(request('/auth/callback?token_hash=abc&type=totp'));
    expect(auth.verifyOtp).not.toHaveBeenCalled();
    expect(response.headers.get('location')).toBe(
      'https://app.example/sign-in?error=auth_callback_failed',
    );
  });

  it('verifies an allowed OTP type and sends recovery to reset-password only', async () => {
    const auth = fakeSupabase();
    const response = await callback(
      request('/auth/callback?token_hash=abc&type=recovery&next=https://evil.example/steal'),
    );
    expect(auth.verifyOtp).toHaveBeenCalledWith({ token_hash: 'abc', type: 'recovery' });
    expect(response.headers.get('location')).toBe('https://app.example/reset-password');
  });

  it('exchanges a PKCE code and rejects a hostile next redirect', async () => {
    const auth = fakeSupabase();
    const response = await callback(request('/auth/callback?code=code-1&next=//evil.example/home'));
    expect(auth.exchangeCodeForSession).toHaveBeenCalledWith('code-1');
    expect(response.headers.get('location')).toBe('https://app.example/home');
  });

  it('reports a failed code exchange as a callback error', async () => {
    createServerSupabaseMock.mockResolvedValue({
      auth: { exchangeCodeForSession: vi.fn().mockResolvedValue({ error: new Error('bad code') }) },
    });
    const response = await callback(request('/auth/callback?code=bad'));
    expect(response.headers.get('location')).toBe(
      'https://app.example/sign-in?error=auth_callback_failed',
    );
  });

  it('reports auth not configured without a fake session', async () => {
    createServerSupabaseMock.mockResolvedValue(null);
    const response = await callback(request('/auth/confirm?token_hash=abc&type=signup'));
    expect(response.headers.get('location')).toBe(
      'https://app.example/sign-in?error=auth_not_configured',
    );
  });
});

describe('auth confirm route', () => {
  beforeEach(() => {
    createServerSupabaseMock.mockReset();
  });

  it('rejects missing or unknown OTP types', async () => {
    const auth = fakeSupabase();
    for (const path of [
      '/auth/confirm?token_hash=abc',
      '/auth/confirm?token_hash=abc&type=totp',
      '/auth/confirm?type=signup',
    ]) {
      const response = await confirm(request(path));
      expect(response.headers.get('location')).toBe(
        'https://app.example/sign-in?error=auth_callback_failed',
      );
    }
    expect(auth.verifyOtp).not.toHaveBeenCalled();
  });

  it('verifies signup and uses a safe internal redirect', async () => {
    const auth = fakeSupabase();
    const response = await confirm(
      request('/auth/confirm?token_hash=abc&type=signup&next=%2Fonboarding'),
    );
    expect(auth.verifyOtp).toHaveBeenCalledWith({ token_hash: 'abc', type: 'signup' });
    expect(response.headers.get('location')).toBe('https://app.example/onboarding');
  });

  it('handles a Supabase verification error without reflecting details', async () => {
    createServerSupabaseMock.mockResolvedValue({
      auth: { verifyOtp: vi.fn().mockResolvedValue({ error: { message: 'internal details' } }) },
    });
    const response = await confirm(request('/auth/confirm?token_hash=abc&type=email'));
    expect(response.headers.get('location')).toBe(
      'https://app.example/verify-email?status=error',
    );
  });
});
