import type { Metadata } from 'next';
import { VerifyEmailPanel } from '@/components/auth/RecoveryForms';

export const metadata: Metadata = { title: 'Verify email' };

export default async function VerifyEmailPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const raw = Array.isArray(params.status) ? params.status[0] : params.status;
  return <VerifyEmailPanel status={raw} />;
}
