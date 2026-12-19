/**
 * OAuth providers are shown only when the deployment explicitly enables them
 * with NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS and the provider is enabled in the
 * Supabase project. No button is rendered for unconfigured providers.
 */

export type OAuthProvider = 'google' | 'github';

const SUPPORTED: OAuthProvider[] = ['google', 'github'];

export const OAUTH_LABELS: Record<OAuthProvider, string> = {
  google: 'Continue with Google',
  github: 'Continue with GitHub',
};

export function configuredOAuthProviders(): OAuthProvider[] {
  const raw = process.env.NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS || '';
  const configured = raw
    .split(',')
    .map((item) => item.trim().toLowerCase())
    .filter((item): item is OAuthProvider => SUPPORTED.includes(item as OAuthProvider));
  return Array.from(new Set(configured));
}
