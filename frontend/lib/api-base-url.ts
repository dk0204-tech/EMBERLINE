// Default API base URLs
export const PRODUCTION_API_BASE_URL = 'https://emberline-api.onrender.com';
export const DEVELOPMENT_API_BASE_URL = 'http://localhost:8000';

// Normalize trailing slashes
export function normalizeApiBaseUrl(value: string): string {
  return value.trim().replace(/\/+$/, '');
}

// Resolve API base URL from env, respecting explicit env var and environment
export function resolveApiBaseUrl(env: {
  NODE_ENV?: string;
  NEXT_PUBLIC_API_BASE_URL?: string;
}): string {
  const explicit = env.NEXT_PUBLIC_API_BASE_URL;
  if (explicit && explicit.trim() !== '') {
    return normalizeApiBaseUrl(explicit);
  }
  const isProduction = env.NODE_ENV === 'production';
  const base = isProduction ? PRODUCTION_API_BASE_URL : DEVELOPMENT_API_BASE_URL;
  return normalizeApiBaseUrl(base);
}

// Resolve CSP connect-src origin from env
export function resolveApiOrigin(env: {
  NODE_ENV?: string;
  NEXT_PUBLIC_API_BASE_URL?: string;
}): string {
  const base = resolveApiBaseUrl(env);
  try {
    return new URL(base).origin;
  } catch {
    return base;
  }
}

// Infer if current env is production
export function isProductionEnv(env: { NODE_ENV?: string }): boolean {
  return env.NODE_ENV === 'production';
}
