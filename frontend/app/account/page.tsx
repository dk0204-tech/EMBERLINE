import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { AccountPanel } from '@/components/workspace/AccountPanel';

export const metadata: Metadata = { title: 'Account' };

export default function AccountPage() {
  return (
    <ProtectedPage path="/account">
      <AppShell active="account" title="Account" subtitle="Profile, preferences and security">
        <AccountPanel />
      </AppShell>
    </ProtectedPage>
  );
}
