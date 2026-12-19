import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const authMock = { token: 'token-a', ready: true };
vi.mock('@/hooks/useAuth', () => ({ useAuth: () => authMock }));

const phase11ApiMock = vi.hoisted(() => ({
  documents: vi.fn(),
  collections: vi.fn(),
  createCollection: vi.fn(),
  renameCollection: vi.fn(),
  deleteCollection: vi.fn(),
  addCollectionDocuments: vi.fn(),
  removeCollectionDocuments: vi.fn(),
  searchCollection: vi.fn(),
  ingestDocument: vi.fn(),
  deleteDocument: vi.fn(),
}));
vi.mock('@/lib/phase11-api', () => ({ phase11Api: phase11ApiMock }));

const searchDocumentsMock = vi.hoisted(() => vi.fn());
vi.mock('@/lib/api', () => ({ api: { searchDocuments: searchDocumentsMock } }));

import { LibraryWorkspace } from '@/components/library/LibraryWorkspace';

const DOC_A = {
  id: 'doc-a',
  filename: 'alpha.txt',
  mime: 'text/plain',
  page_count: 1,
  char_count: 120,
  chunk_count: 2,
  created_at: '2026-12-18T00:00:00Z',
};
const DOC_B = {
  id: 'doc-b',
  filename: 'beta.txt',
  mime: 'text/plain',
  page_count: 2,
  char_count: 240,
  chunk_count: 4,
  created_at: '2026-12-18T00:00:00Z',
};

beforeEach(() => {
  Object.values(phase11ApiMock).forEach((fn) => fn.mockReset());
  searchDocumentsMock.mockReset();
  phase11ApiMock.documents.mockResolvedValue({ documents: [DOC_A, DOC_B] });
  phase11ApiMock.collections.mockResolvedValue({ collections: [] });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('Phase 12 Knowledge Library collections', () => {
  it('shows the empty collections state and creates a collection', async () => {
    phase11ApiMock.createCollection.mockResolvedValue({
      id: 'col-1',
      name: 'Contract review',
      document_ids: [],
    });

    render(<LibraryWorkspace />);

    expect(
      await screen.findByText('No collections yet. Create one, then add your documents.'),
    ).toBeTruthy();

    fireEvent.change(screen.getByLabelText('New collection name'), {
      target: { value: 'Contract review' },
    });
    fireEvent.click(screen.getByRole('button', { name: /create collection/i }));

    await waitFor(() =>
      expect(phase11ApiMock.createCollection).toHaveBeenCalledWith('token-a', 'Contract review'),
    );
    expect((await screen.findAllByText(/Contract review/)).length).toBeGreaterThan(0);
  });

  it('adds selected documents to a collection and searches within it', async () => {
    const created = { id: 'col-1', name: 'Cases', document_ids: [] as string[] };
    phase11ApiMock.collections.mockResolvedValue({ collections: [created] });
    phase11ApiMock.addCollectionDocuments.mockResolvedValue({
      id: 'col-1',
      name: 'Cases',
      document_ids: ['doc-a'],
    });
    phase11ApiMock.searchCollection.mockResolvedValue({
      hits: [
        {
          document_id: 'doc-a',
          filename: 'alpha.txt',
          page: 2,
          chunk_index: 1,
          content: 'The contract renews automatically in June.',
          score: 0.5,
        },
      ],
      searched_documents: 1,
      retrieval: 'full_text',
    });

    render(<LibraryWorkspace />);
    await screen.findByText(/No documents in this collection yet/);

    fireEvent.click(screen.getByRole('button', { name: 'alpha.txt' }));
    fireEvent.click(screen.getByRole('button', { name: /Add selected \(1\)/i }));

    await waitFor(() =>
      expect(phase11ApiMock.addCollectionDocuments).toHaveBeenCalledWith('col-1', 'token-a', [
        'doc-a',
      ]),
    );

    fireEvent.click(screen.getByRole('button', { name: /Search collection/i }));
    const input = await screen.findByLabelText(/Search inside “Cases”/);
    fireEvent.change(input, { target: { value: 'contract renewal' } });
    fireEvent.submit(input.closest('form') as HTMLFormElement);

    await waitFor(() =>
      expect(phase11ApiMock.searchCollection).toHaveBeenCalledWith(
        'col-1',
        'token-a',
        'contract renewal',
      ),
    );
    expect(
      await screen.findByText('The contract renews automatically in June.'),
    ).toBeTruthy();
    expect(screen.getByText(/1 document\(s\) · full_text/)).toBeTruthy();
  });

  it('renames, removes a document from, and deletes a collection', async () => {
    const created = { id: 'col-1', name: 'Cases', document_ids: ['doc-a'] };
    phase11ApiMock.collections.mockResolvedValue({ collections: [created] });
    phase11ApiMock.renameCollection.mockResolvedValue({
      id: 'col-1',
      name: 'Renamed cases',
      document_ids: ['doc-a'],
    });
    phase11ApiMock.removeCollectionDocuments.mockResolvedValue({
      id: 'col-1',
      name: 'Renamed cases',
      document_ids: [],
    });
    phase11ApiMock.deleteCollection.mockResolvedValue(undefined);
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);

    render(<LibraryWorkspace />);
    await screen.findByText(/· 1 document\(s\)/);

    fireEvent.click(screen.getByRole('button', { name: 'Rename Cases' }));
    fireEvent.change(screen.getByLabelText('Collection name'), {
      target: { value: 'Renamed cases' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(phase11ApiMock.renameCollection).toHaveBeenCalledWith(
        'col-1',
        'token-a',
        'Renamed cases',
      ),
    );
    expect(await screen.findByText(/Renamed cases/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Remove alpha.txt from Renamed cases' }));
    await waitFor(() =>
      expect(phase11ApiMock.removeCollectionDocuments).toHaveBeenCalledWith('col-1', 'token-a', [
        'doc-a',
      ]),
    );

    fireEvent.click(screen.getByRole('button', { name: 'Delete Renamed cases' }));
    await waitFor(() => expect(phase11ApiMock.deleteCollection).toHaveBeenCalledWith('col-1', 'token-a'));
    expect(confirmSpy).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Delete Renamed cases' })).toBeNull());
  });
});
