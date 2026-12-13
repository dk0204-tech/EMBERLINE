import { describe, expect, it, vi } from 'vitest';
import { ApiError, parseSSEBlock, streamChat } from '@/lib/api';

describe('SSE parsing', () => {
  it('reads event names and JSON data', () => {
    const parsed = parseSSEBlock('event: delta\ndata: {"text":"hello"}');
    expect(parsed).toEqual({ event: 'delta', data: { text: 'hello' } });
  });

  it('joins multi-line data and tolerates unknown fields', () => {
    const parsed = parseSSEBlock('id: 1\nevent: done\ndata: {"text":"a",\ndata: "b":2}');
    expect(parsed).toEqual({ event: 'done', data: { text: 'a', b: 2 } });
  });

  it('returns null without data or broken JSON', () => {
    expect(parseSSEBlock('event: ping')).toBeNull();
    expect(parseSSEBlock('event: delta\ndata: {oops')).toBeNull();
  });
});

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

describe('streamChat', () => {
  it('delivers deltas and the done event from an SSE response', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          streamOf([
            'event: meta\ndata: {"request_id":"r1","model":"m","provider":"gemini"}\n\n',
            'event: delta\ndata: {"text":"Hel"}\n\nevent: delta\ndata: {"text":"lo"}\n\n',
            'event: done\ndata: {"text":"Hello","conversation_id":"c1"}\n\n',
          ]),
          { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
        ),
      ),
    );
    const deltas: string[] = [];
    let doneText = '';
    let metaModel = '';
    await streamChat(
      { messages: [{ role: 'user', content: 'hi' }], requestId: 'r1' },
      {
        onMeta: (meta) => {
          metaModel = meta.model;
        },
        onDelta: (text) => deltas.push(text),
        onDone: (data) => {
          doneText = data.text;
        },
        onError: (error) => {
          throw error;
        },
      },
    );
    expect(metaModel).toBe('m');
    expect(deltas.join('')).toBe('Hello');
    expect(doneText).toBe('Hello');
    vi.unstubAllGlobals();
  });

  it('reports a structured API error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(JSON.stringify({ error: { code: 'provider_unavailable', message: 'No provider' } }), {
          status: 503,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    );
    const state: { caught: ApiError | null } = { caught: null };
    await streamChat(
      { messages: [{ role: 'user', content: 'hi' }], requestId: 'r2' },
      {
        onDelta: () => undefined,
        onDone: () => undefined,
        onError: (error) => {
          state.caught = error;
        },
      },
    );
    expect(state.caught?.code).toBe('provider_unavailable');
    expect(state.caught?.status).toBe(503);
    vi.unstubAllGlobals();
  });

  it('reports an interrupted stream when no done event arrives', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(streamOf(['event: delta\ndata: {"text":"partial"}\n\n']), {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }),
      ),
    );
    let code = '';
    await streamChat(
      { messages: [{ role: 'user', content: 'hi' }], requestId: 'r3' },
      {
        onDelta: () => undefined,
        onDone: () => undefined,
        onError: (error) => {
          code = error.code;
        },
      },
    );
    expect(code).toBe('stream_interrupted');
    vi.unstubAllGlobals();
  });
});
