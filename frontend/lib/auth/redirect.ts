/**
 * Redirect safety helpers. Every post-auth redirect goes through this
 * allowlist. Absolute external URLs, protocol-relative URLs, backslashes and
 * control characters are rejected.
 */

const APP_PREFIXES = [
  '/home',
  '/chat',
  '/projects',
  '/prompts',
  '/workflows',
  '/memory',
  '/library',
  '/account',
  '/settings',
  '/forge',
  '/onboarding',
  '/images',
  '/audio',
  '/models',
] as const;

const AUTH_ONLY_PATHS = ['/reset-password', '/verify-email'] as const;

/** Paths that require a verified Supabase session on the server. */
export const PROTECTED_PREFIXES = [
  '/home',
  '/projects',
  '/prompts',
  '/workflows',
  '/memory',
  '/library',
  '/account',
  '/forge',
  '/onboarding',
] as const;

function matchesPrefix(pathname: string, prefixes: readonly string[]): boolean {
  return prefixes.some((prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`));
}

function isAllowed(pathname: string): boolean {
  if (pathname === '/') return true;
  if (matchesPrefix(pathname, APP_PREFIXES)) return true;
  return (AUTH_ONLY_PATHS as readonly string[]).includes(pathname);
}

export function sanitizeRedirect(raw: string | null | undefined, fallback = '/home'): string {
  if (typeof raw !== 'string') return fallback;
  const value = raw.trim();
  if (!value || value.length > 512) return fallback;
  if (!value.startsWith('/') || value.startsWith('//')) return fallback;
  if (value.includes('\\') || /[\u0000-\u001f\u007f]/.test(value)) return fallback;
  let parsed: URL;
  try {
    parsed = new URL(value, 'https://emberline.invalid');
  } catch {
    return fallback;
  }
  // Reject anything that resolves to another origin or that embeds credentials.
  if (parsed.origin !== 'https://emberline.invalid') return fallback;
  if (parsed.username || parsed.password) return fallback;
  if (!isAllowed(parsed.pathname)) return fallback;
  return `${parsed.pathname}${parsed.search}${parsed.hash}`;
}

export function isProtectedPath(pathname: string): boolean {
  return matchesPrefix(pathname, PROTECTED_PREFIXES);
}

export const ALLOWED_REDIRECT_PREFIXES = APP_PREFIXES;
