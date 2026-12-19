// Regression tests for API base URL resolution and CSP origin
import { describe, expect, it } from 'vitest';

// Import the resolver functions (not dependent on Next.js bundling)
import {
  normalizeApiBaseUrl,
  resolveApiBaseUrl,
  resolveApiOrigin,
  PRODUCTION_API_BASE_URL,
  DEVELOPMENT_API_BASE_URL,
} from '@/lib/api-base-url';


describe('api-base-url: normalize', () => {
  it('removes trailing slashes', () => {
    expect(normalizeApiBaseUrl('https://example.com/')).toBe('https://example.com');
    expect(normalizeApiBaseUrl('https://example.com//')).toBe('https://example.com');
    expect(normalizeApiBaseUrl('http://localhost:8000')).toBe('http://localhost:8000');
  });
});

describe('api-base-url: resolveApiBaseUrl', () => {
  it('production with env var set uses the env var', () => {
    const result = resolveApiBaseUrl({
      NODE_ENV: 'production',
      NEXT_PUBLIC_API_BASE_URL: 'https://custom.example.com',
    });
    expect(result).toBe('https://custom.example.com');
  });

  it('production without env var defaults to render URL', () => {
    const result = resolveApiBaseUrl({ NODE_ENV: 'production' });
    expect(result).toBe(PRODUCTION_API_BASE_URL);
  });

  it('development without env var defaults to localhost', () => {
    const result = resolveApiBaseUrl({ NODE_ENV: 'development' });
    expect(result).toBe(DEVELOPMENT_API_BASE_URL);
  });

  it('development with env var set uses the env var', () => {
    const result = resolveApiBaseUrl({
      NODE_ENV: 'development',
      NEXT_PUBLIC_API_BASE_URL: 'http://my-local:9000',
    });
    expect(result).toBe('http://my-local:9000');
  });

  it('empty env var falls back to default', () => {
    const result = resolveApiBaseUrl({
      NODE_ENV: 'production',
      NEXT_PUBLIC_API_BASE_URL: '',
    });
    expect(result).toBe(PRODUCTION_API_BASE_URL);
  });

  it('whitespace-only env var falls back to default', () => {
    const result = resolveApiBaseUrl({
      NODE_ENV: 'production',
      NEXT_PUBLIC_API_BASE_URL: '   ',
    });
    expect(result).toBe(PRODUCTION_API_BASE_URL);
  });

  it('production with trailing slash env var normalizes', () => {
    const result = resolveApiBaseUrl({
      NODE_ENV: 'production',
      NEXT_PUBLIC_API_BASE_URL: 'https://emberline-api.onrender.com/',
    });
    expect(result).toBe('https://emberline-api.onrender.com');
  });

  it('does not accidentally select localhost as production default', () => {
    const result = resolveApiBaseUrl({ NODE_ENV: 'production' });
    expect(result).not.toBe('http://localhost:8000');
  });
});

describe('api-base-url: resolveApiOrigin', () => {
  it('production CSP includes the Render API origin', () => {
    const origin = resolveApiOrigin({ NODE_ENV: 'production' });
    expect(origin).toBe('https://emberline-api.onrender.com');
  });

  it('development CSP includes localhost origin', () => {
    const origin = resolveApiOrigin({ NODE_ENV: 'development' });
    expect(origin).toBe('http://localhost:8000');
  });

  it('origin normalizes trailing slashes', () => {
    const origin = resolveApiOrigin({
      NODE_ENV: 'production',
      NEXT_PUBLIC_API_BASE_URL: 'https://emberline-api.onrender.com/',
    });
    expect(origin).toBe('https://emberline-api.onrender.com');
  });
});
