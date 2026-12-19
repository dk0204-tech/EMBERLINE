import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const authMock = { token: 'token-a', ready: true };
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => authMock }));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock('next/link', () => ({
  default: ({
    href,
    children,
    ...props
  }: {
    href: string;
    children: React.ReactNode;
    [key: string]: unknown;
  }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const phase11ApiMock = vi.hoisted(() => ({
  project: vi.fn(),
  projectKnowledge: vi.fn(),
  collections: vi.fn(),
  attachProjectCollections: vi.fn(),
  detachProjectCollection: vi.fn(),
  updateProject: vi.fn(),
  deleteProject: vi.fn(),
  attachProjectDocuments: vi.fn(),
  detachProjectDocument: vi.fn(),
  createMemory: vi.fn(),
  updateMemory: vi.fn(),
  deleteMemory: vi.fn(),
}));
vi.mock('@/lib/phase11-api', () => ({ phase11Api: phase11ApiMock }));

const apiMock = vi.hoisted(() => ({
  documents: vi.fn(),
  models: vi.fn(),
}));
vi.mock('@/lib/api', () => ({ api: apiMock }));

import { ProjectDetailView } from '@/components/projects/ProjectDetailView';

const baseProject = {
  id: 'project-1',
  name: 'Lease review',
  description: 'Review lease documents',
  icon: 'folder',
  preferred_model: null,
  archived: false,
  created_at: '2026-12-18T00:00:00Z',
  updated_at: '2026-12-18T00:00:00Z',
  conversation_count: 0,
  document_count: 0,
  instructions: '',
  documents: [],
  conversations: [],
  memory: [],
  collections: [] as { id: string; name: string; document_count: number }[],
};

const overview = {
  project_id: 'project-1',
  collections: [],
  total_collections: 0,
  total_documents: 0,
  indexed_documents: 0,
  awaiting_indexing: 0,
  failed_indexing: 0,
  retrieval: {
    available: false,
    lexical_available: false,
    semantic_available: false,
    hybrid_available: false,
    default_method: 'unavailable',
    embedding_model: null,
  },
};

beforeEach(() => {
  Object.values(phase11ApiMock).forEach((fn) => fn.mockReset());
  apiMock.documents.mockReset();
  apiMock.models.mockReset();
  apiMock.documents.mockResolvedValue({ documents: [] });
  apiMock.models.mockResolvedValue({ models: [] });
  phase11ApiMock.project.mockResolvedValue(baseProject);
  phase11ApiMock.projectKnowledge.mockResolvedValue(overview);
  phase11ApiMock.collections.mockResolvedValue({
    collections: [
      { id: 'col-1', name: 'Lease collection', document_ids: ['doc-1', 'doc-2'] },
      { id: 'col-2', name: 'Solar notes', document_ids: [] },
    ],
  });
});

describe('Phase 12 project knowledge', () => {
  it('shows knowledge overview and attaches a collection', async () => {
    const attachedProject = {
      ...baseProject,
      collections: [{ id: 'col-1', name: 'Lease collection', document_count: 2 }],
    };
    phase11ApiMock.attachProjectCollections.mockResolvedValue(attachedProject);
    phase11ApiMock.projectKnowledge
      .mockResolvedValueOnce(overview)
      .mockResolvedValue({
        ...overview,
        collections: [{ id: 'col-1', name: 'Lease collection', document_count: 2 }],
        total_collections: 1,
        total_documents: 2,
        indexed_documents: 2,
        retrieval: {
          ...overview.retrieval,
          available: true,
          lexical_available: true,
          default_method: 'lexical',
        },
      });

    render(<ProjectDetailView projectId="project-1" />);

    expect(await screen.findByText('Project knowledge')).toBeTruthy();
    expect(screen.getByText('No collections attached. Project chat uses only directly attached documents.')).toBeTruthy();
    expect(screen.getByText(/Retrieval: unavailable/)).toBeTruthy();

    const checkboxes = screen.getAllByRole('checkbox');
    expect(checkboxes.length).toBe(2);
    fireEvent.click(checkboxes[0]);
    fireEvent.click(screen.getByRole('button', { name: 'Attach selected (1)' }));

    await waitFor(() =>
      expect(phase11ApiMock.attachProjectCollections).toHaveBeenCalledWith('project-1', 'token-a', [
        'col-1',
      ]),
    );
    expect(await screen.findByText('Lease collection')).toBeTruthy();
    expect(await screen.findByText(/Retrieval: lexical/)).toBeTruthy();
  });

  it('detaches an attached collection without deleting it', async () => {
    phase11ApiMock.project.mockResolvedValue({
      ...baseProject,
      collections: [{ id: 'col-1', name: 'Lease collection', document_count: 2 }],
    });
    phase11ApiMock.detachProjectCollection.mockResolvedValue(baseProject);

    render(<ProjectDetailView projectId="project-1" />);

    await screen.findByText('Lease collection');
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    await waitFor(() =>
      expect(phase11ApiMock.detachProjectCollection).toHaveBeenCalledWith(
        'project-1',
        'col-1',
        'token-a',
      ),
    );
    expect(await screen.findByText(/collection and its documents were kept/)).toBeTruthy();
  });
});
