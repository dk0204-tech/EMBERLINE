import { afterEach, describe, expect, it, vi } from 'vitest';
import { phase11Api } from '@/lib/phase11-api';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Phase 12 knowledge API client', () => {
  it('attaches and detaches project collections with encoded ids', async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      jsonResponse({ id: 'project 1', collections: [] }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await phase11Api.attachProjectCollections('project 1', 'token-a', ['col-1', 'col-2']);
    await phase11Api.detachProjectCollection('project 1', 'col 2', 'token-a');

    const first = fetchMock.mock.calls[0] as [string, RequestInit];
    const second = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(String(first[0])).toMatch(/\/api\/v1\/projects\/project%201\/collections$/);
    expect(first[1].method).toBe('POST');
    expect((first[1].headers as Record<string, string>).Authorization).toBe('Bearer token-a');
    expect(JSON.parse(String(first[1].body))).toEqual({ collection_ids: ['col-1', 'col-2'] });
    expect(String(second[0])).toMatch(/\/api\/v1\/projects\/project%201\/collections\/col%202$/);
    expect(second[1].method).toBe('DELETE');
  });

  it('reads project knowledge, document pages and requests reindex', async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      jsonResponse({ project_id: 'project-1', collections: [] }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await phase11Api.projectKnowledge('project-1', 'token-a');
    await phase11Api.documentPages('doc 1', 'token-a');
    fetchMock.mockImplementationOnce(async () =>
      jsonResponse({ document_id: 'doc 1', chunk_count: 0, model_id: 'm', dimensions: 3 }),
    );
    await phase11Api.reindexDocument('doc 1', 'token-a');

    const knowledge = fetchMock.mock.calls[0] as [string, RequestInit];
    const pages = fetchMock.mock.calls[1] as [string, RequestInit];
    const reindex = fetchMock.mock.calls[2] as [string, RequestInit];
    expect(String(knowledge[0])).toMatch(/\/api\/v1\/projects\/project-1\/knowledge$/);
    expect(String(pages[0])).toMatch(/\/api\/v1\/documents\/doc%201\/pages$/);
    expect(String(reindex[0])).toMatch(/\/api\/v1\/documents\/doc%201\/reindex$/);
    expect(reindex[1].method).toBe('POST');
  });

  it('sends retrieval mode in collection search only when requested', async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      jsonResponse({ hits: [], searched_documents: 0, retrieval: 'no_match' }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await phase11Api.searchCollection('col-1', 'token-a', 'renewal');
    await phase11Api.searchCollection('col-1', 'token-a', 'renewal', 'hybrid');
    const first = JSON.parse(String((fetchMock.mock.calls[0] as [string, RequestInit])[1].body));
    const second = JSON.parse(String((fetchMock.mock.calls[1] as [string, RequestInit])[1].body));
    expect(first).toEqual({ query: 'renewal', mode: 'lexical' });
    expect(second).toEqual({ query: 'renewal', mode: 'hybrid' });
  });
});
