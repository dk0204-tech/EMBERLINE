import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { ProjectsWorkspace } from '@/components/projects/ProjectsWorkspace';

export const metadata: Metadata = { title: 'Projects' };

export default function ProjectsPage() {
  return (
    <ProtectedPage path="/projects">
      <AppShell active="projects" title="Projects" subtitle="Project-isolated workspaces">
        <ProjectsWorkspace />
      </AppShell>
    </ProtectedPage>
  );
}
