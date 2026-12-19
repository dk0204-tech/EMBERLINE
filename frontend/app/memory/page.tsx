import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { MemoryWorkspace } from '@/components/memory/MemoryWorkspace';

export const metadata: Metadata = { title: 'Memory' };

export default function MemoryPage() {
  return (
    <ProtectedPage path="/memory">
      <AppShell active="memory" title="Memory" subtitle="User-controlled knowledge">
        <MemoryWorkspace />
      </AppShell>
    </ProtectedPage>
  );
}
