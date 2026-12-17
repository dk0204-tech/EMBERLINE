import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { LibraryWorkspace } from '@/components/library/LibraryWorkspace';

export const metadata: Metadata = { title: 'Knowledge Library' };

export default function LibraryPage() {
  return (
    <ProtectedPage path="/library">
      <AppShell active="library" title="Knowledge Library" subtitle="Documents, retrieval and sources">
        <LibraryWorkspace />
      </AppShell>
    </ProtectedPage>
  );
}
