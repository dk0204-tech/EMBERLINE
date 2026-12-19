import React from 'react';
import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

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
vi.mock('@/components/shared/Markdown', () => ({
  Markdown: ({ content }: { content: string }) => <div>{content}</div>,
}));

import { ChatMessage } from '@/components/chat/ChatMessage';
import { streamChat } from '@/lib/api';
import type { ChatMessage as ChatMessageType } from '@/lib/types';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Phase 12 chat context and citations', () => {
  it('sends explicit context scope and collection id in the chat request', async () => {
    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'event: meta\ndata: {"request_id":"r1","model":"dk_alpha","provider":"gemini","retrieval_scope":"project+collection"}\n\n' +
              'event: sources\ndata: {"sources":[{"document_id":"d1","filename":"lease.txt","page":2,"chunk_index":0,"retrieval":"hybrid","score":0.5,"snippet":"The lease renews in June."}],"retrieval":"hybrid","retrieval_metadata":{"method":"hybrid","documents_searched":1,"selected_chunks":1,"duration_ms":12},"retrieval_scope":"project+collection"}\n\n' +
              'event: done\ndata: {"text":"Answer [S1]","conversation_id":"c1","model":"dk_alpha"}\n\n',
          ),
        );
        controller.close();
      },
    });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const sourcesSpy = vi.fn();
    await streamChat(
      {
        messages: [{ role: 'user', content: 'When does the lease renew?' }],
        model: 'dk_alpha',
        projectId: 'project-1',
        contextScope: 'collection',
        collectionId: 'col-1',
        requestId: 'r1',
        token: 'token-a',
      },
      { onDelta: vi.fn(), onDone: vi.fn(), onError: vi.fn(), onSources: sourcesSpy },
    );

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const body = JSON.parse(String(init.body));
    expect(body.context_scope).toBe('collection');
    expect(body.collection_id).toBe('col-1');
    expect(body.project_id).toBe('project-1');
    expect(sourcesSpy).toHaveBeenCalledWith(
      expect.arrayContaining([expect.objectContaining({ document_id: 'd1', chunk_index: 0 })]),
      'hybrid',
      expect.objectContaining({ method: 'hybrid', documents_searched: 1 }),
      'project+collection',
    );
  });

  it('renders numbered sources with metadata and warns on unknown citation markers', () => {
    const message: ChatMessageType = {
      id: 'm1',
      role: 'assistant',
      content: 'The lease renews in June [S1] but other terms [S9].',
      createdAt: Date.now(),
      retrievalScope: 'project',
      retrievalMetadata: {
        method: 'hybrid',
        documents_searched: 3,
        selected_chunks: 1,
        duration_ms: 14,
      },
      sources: [
        {
          document_id: 'd1',
          filename: 'lease.txt',
          page: 2,
          chunk_index: 0,
          retrieval: 'hybrid',
          score: 0.5,
          snippet: 'The lease renews automatically in June.',
          collection: 'Lease collection',
        },
      ],
    };

    render(
      <ChatMessage
        message={message}
        isStreaming={false}
        canRegenerate={false}
        onEdit={vi.fn()}
        onRegenerate={vi.fn()}
      />,
    );

    expect(screen.getByText(/Sources \(1\) · hybrid/)).toBeTruthy();
    expect(screen.getByText(/3 document\(s\) searched · 1 passage\(s\) selected · 14 ms/)).toBeTruthy();
    expect(screen.getByText('S1')).toBeTruthy();
    expect(screen.getByRole('link', { name: /lease.txt · page 2/ }).getAttribute('href')).toBe(
      '/library?doc=d1&page=2',
    );
    expect(screen.getByText('The lease renews automatically in June.')).toBeTruthy();
    expect(screen.getByText(/collection Lease collection/)).toBeTruthy();
    expect(screen.getByText(/Ignored unknown citation marker\(s\): \[S9\]/)).toBeTruthy();
  });
});
