import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { WorkflowStudio } from '@/components/workflows/WorkflowStudio';

export const metadata: Metadata = { title: 'Workflow Studio' };

export default function WorkflowsPage() {
  return (
    <ProtectedPage path="/workflows">
      <AppShell active="workflows" title="Workflow Studio" subtitle="Controlled sequential AI steps">
        <WorkflowStudio />
      </AppShell>
    </ProtectedPage>
  );
}
