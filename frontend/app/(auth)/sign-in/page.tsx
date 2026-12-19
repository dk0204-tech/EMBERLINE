import type { Metadata } from 'next';
import { SignInForm } from '@/components/auth/SignInForm';
import { sanitizeRedirect } from '@/lib/auth/redirect';

export const metadata: Metadata = { title: 'Sign in' };

type SearchParams = Record<string, string | string[] | undefined>;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<SearchParams>;
}) {
  const params = await searchParams;
  const next = sanitizeRedirect(first(params.next), '/home');
  const code = first(params.error);
  let initialError: string | undefined;
  if (code === 'auth_not_configured') {
    initialError = 'Authentication is not configured on this deployment.';
  } else if (code === 'auth_callback_failed') {
    initialError = 'Sign-in could not be completed. The link may be invalid or expired. Try again.';
  } else if (code === 'session_expired') {
    initialError = 'Your session has expired. Sign in again to continue.';
  }
  return (
    <SignInForm
      next={next}
      initialError={initialError}
      signedOut={first(params.signed_out) === '1'}
    />
  );
}
