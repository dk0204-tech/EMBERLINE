import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { ProjectDetailView } from '@/components/projects/ProjectDetailView';

export const metadata: Metadata = { title: 'Project' };

export default async function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <ProtectedPage path={`/projects/${id}`}>
      <AppShell active="projects" title="Project" subtitle="Instructions, documents and project memory">
        <ProjectDetailView projectId={id} />
      </AppShell>
    </ProtectedPage>
  );
}
