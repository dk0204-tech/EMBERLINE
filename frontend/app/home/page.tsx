import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { HomeDashboard } from '@/components/workspace/HomeDashboard';

export const metadata: Metadata = { title: 'Home' };

export default function HomePage() {
  return (
    <ProtectedPage path="/home">
      <AppShell active="home" title="Home" subtitle="Personal AI workspace">
        <HomeDashboard />
      </AppShell>
    </ProtectedPage>
  );
}
