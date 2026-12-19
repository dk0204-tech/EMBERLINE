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

describe('Phase 12 collections API client', () => {
  it('creates a collection with the bearer token and JSON body', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ id: 'col-1', name: 'Cases', document_ids: [] }, 201));
    vi.stubGlobal('fetch', fetchMock);

    const created = await phase11Api.createCollection('token-a', 'Cases');
    expect(created.id).toBe('col-1');

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(String(url)).toMatch(/\/api\/v1\/collections$/);
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer token-a');
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(JSON.parse(String(init.body))).toEqual({ name: 'Cases' });
  });

  it('searches one collection with an encoded id', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ hits: [], searched_documents: 0, retrieval: 'no_match' }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await phase11Api.searchCollection('col 1', 'token-a', 'renewal');
    expect(result.hits).toEqual([]);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(String(url)).toMatch(/\/api\/v1\/collections\/col%201\/search$/);
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({ query: 'renewal', mode: 'lexical' });
  });

  it('adds and removes documents with the documented endpoints', async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      jsonResponse({ id: 'col-1', name: 'Cases', document_ids: ['doc-a'] }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await phase11Api.addCollectionDocuments('col-1', 'token-a', ['doc-a']);
    await phase11Api.removeCollectionDocuments('col-1', 'token-a', ['doc-a']);

    const first = fetchMock.mock.calls[0] as [string, RequestInit];
    const second = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(String(first[0])).toMatch(/\/api\/v1\/collections\/col-1\/documents$/);
    expect(first[1].method).toBe('POST');
    expect(JSON.parse(String(first[1].body))).toEqual({ document_ids: ['doc-a'] });
    expect(second[1].method).toBe('DELETE');
    expect(JSON.parse(String(second[1].body))).toEqual({ document_ids: ['doc-a'] });

    fetchMock.mockImplementationOnce(async () => new Response(null, { status: 204 }));
    await phase11Api.deleteCollection('col-1', 'token-a');
    const third = fetchMock.mock.calls[2] as [string, RequestInit];
    expect(third[1].method).toBe('DELETE');
    expect(String(third[0])).toMatch(/\/api\/v1\/collections\/col-1$/);
  });
});
