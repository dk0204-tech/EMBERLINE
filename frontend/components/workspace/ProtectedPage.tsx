import type { ReactNode } from 'react';
import Link from 'next/link';
import { redirect } from 'next/navigation';
import { BrandMark } from '@/components/shared/BrandMark';
import { getServerUser } from '@/lib/supabase/server';

function AuthNotConfigured({ path }: { path: string }) {
  return (
    <div className="onboard-shell">
      <div className="onboard-top">
        <Link href="/" className="auth-brand">
          <BrandMark size={24} />
          <span>Emberline</span>
        </Link>
      </div>
      <div className="onboard-body">
        <div className="onboard-card">
          <span className="ws-eyebrow">Accounts not configured</span>
          <h1>This workspace needs authentication.</h1>
          <p className="onboard-lead">
            The page at <code className="ws-mono">{path}</code> requires a signed-in account. This
            deployment does not have Supabase public credentials configured, so no session can be
            created and no data is shown.
          </p>
          <div className="ws-note" style={{ marginTop: '1.2rem' }}>
            Set <code>NEXT_PUBLIC_SUPABASE_URL</code> and{' '}
            <code>NEXT_PUBLIC_SUPABASE_ANON_KEY</code> in the frontend environment to enable real
            accounts and protected workspace pages.
          </div>
          <div className="onboard-actions">
            <Link href="/chat" className="ws-btn primary" style={{ textDecoration: 'none' }}>
              Continue to guest chat
            </Link>
            <Link href="/" className="ws-btn" style={{ textDecoration: 'none' }}>
              Back to home
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Server-side gate for Phase 11 pages. Verifies the Supabase session on the
 * server and redirects unauthenticated visitors to /sign-in with a safe next
 * parameter. Never performs an auth check only in browser code.
 */
export async function ProtectedPage({
  path,
  children,
}: {
  path: string;
  children: ReactNode;
}) {
  const { user, configured } = await getServerUser();
  if (!configured) return <AuthNotConfigured path={path} />;
  if (!user) {
    redirect(`/sign-in?next=${encodeURIComponent(path)}`);
  }
  return <>{children}</>;
}
