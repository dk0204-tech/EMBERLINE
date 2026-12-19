import { describe, expect, it, vi, beforeEach } from 'vitest';

describe('API_BASE_URL constant (client bundle resolution)', () => {
  beforeEach(() => {
    vi.resetModules();
  });

  it('production without env var defaults to render URL', async () => {
    vi.stubEnv('NODE_ENV', 'production');
    vi.stubEnv('NEXT_PUBLIC_API_BASE_URL', '');
    const mod = await import('@/lib/api');
    expect(mod.API_BASE_URL).toBe('https://emberline-api.onrender.com');
    vi.unstubAllEnvs();
  });

  it('production with env var set uses the env var', async () => {
    vi.stubEnv('NODE_ENV', 'production');
    vi.stubEnv('NEXT_PUBLIC_API_BASE_URL', 'https://custom.example.com/');
    const mod = await import('@/lib/api');
    expect(mod.API_BASE_URL).toBe('https://custom.example.com');
    vi.unstubAllEnvs();
  });

  it('development without env var defaults to localhost', async () => {
    vi.stubEnv('NODE_ENV', 'development');
    vi.stubEnv('NEXT_PUBLIC_API_BASE_URL', '');
    const mod = await import('@/lib/api');
    expect(mod.API_BASE_URL).toBe('http://localhost:8000');
    vi.unstubAllEnvs();
  });

  it('trailing slash normalization', async () => {
    vi.stubEnv('NODE_ENV', 'production');
    vi.stubEnv('NEXT_PUBLIC_API_BASE_URL', 'https://emberline-api.onrender.com/');
    const mod = await import('@/lib/api');
    expect(mod.API_BASE_URL).not.toMatch(/\/$/);
    vi.unstubAllEnvs();
  });

  it('production must not accidentally select localhost', async () => {
    vi.stubEnv('NODE_ENV', 'production');
    vi.stubEnv('NEXT_PUBLIC_API_BASE_URL', '');
    const mod = await import('@/lib/api');
    expect(mod.API_BASE_URL).not.toBe('http://localhost:8000');
    vi.unstubAllEnvs();
  });
});
