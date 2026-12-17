// @vitest-environment node
import { NextRequest } from 'next/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const createServerClientMock = vi.hoisted(() => vi.fn());
vi.mock('@supabase/ssr', () => ({ createServerClient: createServerClientMock }));

import { proxy } from '@/proxy';

function request(path: string) {
  return new NextRequest(new URL(path, 'https://app.example'));
}

function fakeSupabase(user: { id: string } | null) {
  createServerClientMock.mockReturnValue({
    auth: { getUser: vi.fn().mockResolvedValue({ data: { user } }) },
  });
}

describe('next proxy auth gate', () => {
  beforeEach(() => {
    createServerClientMock.mockReset();
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_URL', '');
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_ANON_KEY', '');
  });
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('does not create a Supabase client or fake a session when auth is not configured', async () => {
    const response = await proxy(request('/forge'));
    expect(createServerClientMock).not.toHaveBeenCalled();
    expect(response.headers.get('location')).toBeNull();
  });

  it('redirects unauthenticated users from protected routes to sign-in with the internal path', async () => {
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_URL', 'https://project.supabase.co');
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_ANON_KEY', 'anon-key');
    fakeSupabase(null);
    const response = await proxy(request('/home?tab=recent'));
    expect(createServerClientMock).toHaveBeenCalledTimes(1);
    const location = response.headers.get('location') || '';
    expect(location).toContain('/sign-in');
    expect(location).toContain(`next=${encodeURIComponent('/home?tab=recent')}`);
  });

  it('allows guest chat without a session', async () => {
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_URL', 'https://project.supabase.co');
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_ANON_KEY', 'anon-key');
    fakeSupabase(null);
    const response = await proxy(request('/chat'));
    expect(response.headers.get('location')).toBeNull();
  });

  it('sends signed-in users away from auth pages to a safe internal path only', async () => {
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_URL', 'https://project.supabase.co');
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_ANON_KEY', 'anon-key');
    fakeSupabase({ id: 'user-1' });
    const external = await proxy(request('/sign-in?next=https://evil.example/phish'));
    expect(external.headers.get('location')).toBe('https://app.example/home');

    const internal = await proxy(request('/sign-in?next=%2Fprojects%3Fx%3D1'));
    expect(internal.headers.get('location')).toBe('https://app.example/projects?x=1');
  });

  it('treats a Supabase lookup error as unauthenticated instead of granting access', async () => {
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_URL', 'https://project.supabase.co');
    vi.stubEnv('NEXT_PUBLIC_SUPABASE_ANON_KEY', 'anon-key');
    createServerClientMock.mockReturnValue({
      auth: { getUser: vi.fn().mockRejectedValue(new Error('network down')) },
    });
    const response = await proxy(request('/account'));
    expect(response.headers.get('location')).toContain('/sign-in');
  });
});
