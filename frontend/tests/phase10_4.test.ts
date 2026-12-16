import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import {
  DK_DELTA_MODEL_INFO,
  LOCAL_MODEL_LIMITS,
  LOCAL_MODEL_LIMITS_NOTICE,
  LocalContextLimitError,
  buildLocalMessages,
} from '@/lib/local-inference/model-config';
import {
  LENGTH_OUTPUT_TOKENS,
  estimateContextUsage,
  estimateTextTokens,
  generationControlsFor,
} from '@/lib/context-budget';
import { recommendModels, suggestTask, TASK_OPTIONS } from '@/lib/orchestration';
import { useChat } from '@/hooks/useChat';
import type { ModelInfo } from '@/lib/types';

function model(overrides: Partial<ModelInfo> & { id: string }): ModelInfo {
  return {
    label: overrides.id,
    provider: 'groq',
    vision: false,
    streaming: true,
    context_window: 131_072,
    max_output_tokens: 65_536,
    image_types: [],
    description: '',
    free_tier: true,
    execution_mode: 'hosted',
    ...overrides,
  };
}

function sseResponse(blocks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(blocks.join('')));
      controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Phase 10.4 context estimator and model controls', () => {
  it('uses conservative estimates for code, JSON and non-English text', () => {
    const samples = [
      '{"items":[{"id":1,"ratio":0.14},{"id":2,"ratio":0.28}]}',
      'def f(x):\n    return {"a": [v**2 for v in range(x)]}\n',
      'https://example.com/path?alpha=1&beta=two#section',
      '東京は日本の首都です。混合言語のテストです。'.repeat(5),
    ];
    for (const sample of samples) {
      expect(estimateTextTokens(sample)).toBeGreaterThan(Math.max(1, Math.floor(sample.length / 4)));
    }
  });

  it('shows only controls supported by each model and discloses local limits', () => {
    const local = generationControlsFor(DK_DELTA_MODEL_INFO);
    expect(local.local).toBe(true);
    expect(local.supportedModes).toEqual([]);
    expect(local.lengthOutputs.concise).toBe(LOCAL_MODEL_LIMITS.maxNewTokens);
    expect(local.limitations.join(' ')).toContain('4K context');
    expect(LOCAL_MODEL_LIMITS_NOTICE).toContain('256 output tokens');
    expect(LOCAL_MODEL_LIMITS_NOTICE).toContain('6,000 input characters');
    expect(LOCAL_MODEL_LIMITS_NOTICE).toContain('12 previous messages');
    expect(DK_DELTA_MODEL_INFO.description).toContain('Lightweight');

    const alpha = generationControlsFor(
      model({
        id: 'dk_alpha',
        provider: 'gemini',
        context_window: 1_048_576,
        max_output_tokens: 65_536,
        generation: {
          supported_modes: ['fast', 'balanced', 'deep'],
          supported_lengths: ['concise', 'standard', 'detailed'],
          default_mode: 'balanced',
          default_length: 'standard',
          length_output_tokens: { concise: 1_024, standard: 4_096, detailed: 8_192 },
          reasoning_supported: true,
          reasoning_control: 'thinking_level',
        },
      }),
    );
    expect(alpha.local).toBe(false);
    expect(alpha.supportedModes).toEqual(['fast', 'balanced', 'deep']);
    expect(alpha.supportedLengths).toEqual(['concise', 'standard', 'detailed']);
    expect(alpha.reasoningSupported).toBe(true);
    expect(alpha.lengthOutputs.detailed).toBe(8_192);
  });

  it('uses model-specific image token budgets from generation metadata', () => {
    const images = [
      { mime: 'image/png', data: 'AAAA' },
      { mime: 'image/png', data: 'AAAA' },
      { mime: 'image/png', data: 'AAAA' },
    ];
    const baseGeneration = {
      supported_modes: ['fast', 'balanced', 'deep'],
      supported_lengths: ['concise', 'standard', 'detailed'],
      default_mode: 'balanced',
      default_length: 'standard',
      length_output_tokens: { concise: 1_024, standard: 4_096, detailed: 8_192 },
      reasoning_supported: true,
    };
    const gamma = estimateContextUsage({
      messages: [{ role: 'user', content: 'Compare these.', images }],
      draft: '',
      model: model({
        id: 'dk_gamma',
        vision: true,
        context_window: 131_072,
        max_output_tokens: 16_384,
        generation: { ...baseGeneration, image_tokens_per_image: 2_048 },
      }),
      responseLength: 'concise',
    });
    const gemini = estimateContextUsage({
      messages: [{ role: 'user', content: 'Compare these.', images }],
      draft: '',
      model: model({
        id: 'dk_alpha',
        provider: 'gemini',
        vision: true,
        context_window: 1_048_576,
        max_output_tokens: 65_536,
        generation: { ...baseGeneration, image_tokens_per_image: 1_600 },
      }),
      responseLength: 'concise',
    });
    expect(gamma.estimatedInputTokens - gemini.estimatedInputTokens).toBe(3 * (2_048 - 1_600));
  });

  it('estimates input usage, context limit and response budget without fake precision', () => {
    const usage = estimateContextUsage({
      messages: [{ role: 'user', content: 'hello ' + 'detail '.repeat(80) }],
      draft: 'A new question',
      model: model({ id: 'dk_beta', context_window: 131_072, max_output_tokens: 65_536 }),
      responseLength: 'concise',
    });
    expect(usage.contextWindow).toBe(131_072);
    expect(usage.responseBudgetTokens).toBe(LENGTH_OUTPUT_TOKENS.concise);
    expect(usage.estimatedInputTokens).toBeGreaterThan(0);
    expect(usage.inputRoomTokens).toBeLessThan(usage.contextWindow);
    expect(usage.overLimit).toBe(false);

    const localOver = estimateContextUsage({
      messages: [],
      draft: 'x'.repeat(LOCAL_MODEL_LIMITS.maxContextCharacters + 100),
      model: DK_DELTA_MODEL_INFO,
    });
    expect(localOver.overLimit).toBe(true);
    expect(localOver.localCharacterCount).toBeGreaterThan(localOver.localCharacterLimit);
  });
});

describe('Phase 10.4 local model safety', () => {
  it('rejects an oversized current local message instead of slicing it', () => {
    const huge = 'START-' + 'x'.repeat(LOCAL_MODEL_LIMITS.maxContextCharacters) + '-END';
    expect(() => buildLocalMessages([{ role: 'user', content: huge }])).toThrow(
      LocalContextLimitError,
    );
    try {
      buildLocalMessages([{ role: 'user', content: huge }]);
    } catch (error) {
      expect((error as Error).message).toContain('not truncated');
      expect((error as Error).message).toContain('6,000');
    }
  });

  it('keeps the current message whole and drops only older complete turns', () => {
    const messages = buildLocalMessages(
      [
        { role: 'assistant', content: 'old answer '.repeat(20) },
        { role: 'user', content: 'current question' },
      ],
      { maxMessages: 4, maxCharacters: 50 },
    );
    expect(messages.at(-1)).toEqual({ role: 'user', content: 'current question' });
    expect(messages.some((message) => message.content.includes('old answer'))).toBe(false);
  });

  it('reports an oversized local chat input without calling the network or worker', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useChat({ model: 'dk_delta', conversationId: null, token: null }),
    );
    await act(async () => {
      result.current.send('x'.repeat(LOCAL_MODEL_LIMITS.maxContextCharacters + 1));
    });
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.error).toContain('not truncated');
  });

  it('rejects a token-heavy non-English local input below the character limit', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useChat({ model: 'dk_delta', conversationId: null, token: null }),
    );
    await act(async () => {
      result.current.send('東京は日本の首都です。'.repeat(260));
    });
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.error).toContain('4K context');
  });
});

describe('Phase 10.4 chat request and response metadata', () => {
  it('sends response mode and length and labels output-limit answers incomplete', async () => {
    let sentBody: Record<string, unknown> = {};
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      sentBody = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
      return sseResponse([
        'event: meta\ndata: {"request_id":"r1","model":"dk_beta","provider":"groq","provider_model":"openai/gpt-oss-120b","context":{"truncated":false,"dropped":0,"estimated_tokens":120,"current_user_input_modified":false,"output_reservation_tokens":1024},"generation":{"supported_modes":["fast","balanced","deep"],"supported_lengths":["concise","standard","detailed"],"default_mode":"balanced","default_length":"standard","length_output_tokens":{"concise":1024,"standard":4096,"detailed":8192},"reasoning_supported":true}}\n\n',
        'event: delta\ndata: {"text":"Partial"}\n\n',
        'event: warning\ndata: {"message":"The response reached the selected output limit and is incomplete."}\n\n',
        'event: done\ndata: {"text":"Partial","model":"dk_beta","provider":"groq","provider_model":"openai/gpt-oss-120b","completion_status":"completed_with_length","finish_reason":"length","incomplete":true,"output_truncated":true}\n\n',
      ]);
    });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useChat({
        model: 'dk_beta',
        conversationId: null,
        token: null,
        responseMode: 'deep',
        responseLength: 'concise',
      }),
    );
    await act(async () => {
      result.current.send('hello');
    });
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(sentBody.response_mode).toBe('deep');
    expect(sentBody.response_length).toBe('concise');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.warning).toContain('output limit');
    const answer = result.current.messages.at(-1);
    expect(answer?.content).toBe('Partial');
    expect(answer?.incomplete).toBe(true);
    expect(answer?.completionStatus).toBe('completed_with_length');
    expect(answer?.finishReason).toBe('length');
  });

  it('warns on omitted history from context metadata and keeps current input whole', async () => {
    let sentMessages: { role: string; content: string }[] = [];
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      sentMessages = (JSON.parse(String(init?.body ?? '{}')) as {
        messages: { role: string; content: string }[];
      }).messages;
      return sseResponse([
        'event: meta\ndata: {"request_id":"r2","model":"dk_beta","provider":"groq","context":{"truncated":true,"dropped":3,"dropped_historical_messages":3,"estimated_tokens":900,"notice":"3 earlier messages were left out of this request to stay inside the model context window. The current message was not changed.","current_user_input_modified":false}}\n\n',
        'event: delta\ndata: {"text":"Answer"}\n\n',
        'event: done\ndata: {"text":"Answer","model":"dk_beta","provider":"groq","completion_status":"completed","incomplete":false,"finish_reason":"stop"}\n\n',
      ]);
    });
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() =>
      useChat({ model: 'dk_beta', conversationId: null, token: null }),
    );
    await act(async () => {
      result.current.send('CURRENT-START ' + 'detail '.repeat(30) + 'CURRENT-END');
    });
    await waitFor(() => expect(result.current.streaming).toBe(false));
    expect(result.current.warning).toContain('3 earlier messages were left out');
    expect(sentMessages.at(-1)?.content).toContain('CURRENT-START');
    expect(sentMessages.at(-1)?.content).toContain('CURRENT-END');
    expect(result.current.messages.at(-1)?.incomplete).toBe(false);
  });
});

describe('Phase 10.4 task-aware recommendations', () => {
  it('includes data analysis and long-form writing tasks', () => {
    expect(TASK_OPTIONS.map((item) => item.id)).toContain('data-analysis');
    expect(TASK_OPTIONS.map((item) => item.id)).toContain('long-form-writing');
    expect(suggestTask('Analyze this CSV dataset for trends')).toBe('data-analysis');
    expect(suggestTask('Write a long-form article about backups')).toBe('long-form-writing');
  });

  it('does not recommend dk_delta for complex reasoning and explains why', () => {
    const result = recommendModels(
      [
        model({
          id: 'dk_delta',
          provider: 'browser-local',
          execution_mode: 'browser-local',
          context_window: 4_096,
          max_output_tokens: 256,
          generation: {
            supported_modes: [],
            supported_lengths: ['concise'],
            default_mode: 'fast',
            default_length: 'concise',
            length_output_tokens: { concise: 256 },
            reasoning_supported: false,
            local: true,
          },
        }),
        model({
          id: 'dk_beta',
          provider: 'groq',
          context_window: 131_072,
          max_output_tokens: 65_536,
          generation: {
            supported_modes: ['fast', 'balanced', 'deep'],
            supported_lengths: ['concise', 'standard', 'detailed'],
            default_mode: 'balanced',
            default_length: 'standard',
            length_output_tokens: { concise: 1_024, standard: 4_096, detailed: 8_192 },
            reasoning_supported: true,
            reasoning_control: 'reasoning_effort',
          },
        }),
      ],
      {
        task: 'reasoning',
        executionPreference: 'balanced',
        costPreference: 'balanced',
        automaticSelection: false,
        currentModelId: null,
      },
    );
    expect(result.recommended?.profile.id).toBe('dk_beta');
    const excluded = result.excluded.find((item) => item.profile.id === 'dk_delta');
    expect(excluded?.reason).toMatch(/lightweight local model/i);
    expect(excluded?.reason).toMatch(/not suitable/i);
  });

  it('explains local incompatibility for document summaries', () => {
    const result = recommendModels(
      [
        model({
          id: 'dk_delta',
          provider: 'browser-local',
          execution_mode: 'browser-local',
          context_window: 4_096,
          max_output_tokens: 256,
        }),
        model({ id: 'dk_alpha', provider: 'gemini', context_window: 1_048_576, vision: true }),
      ],
      {
        task: 'document-summary',
        executionPreference: 'balanced',
        costPreference: 'balanced',
        automaticSelection: false,
        currentModelId: null,
      },
    );
    expect(result.recommended?.profile.id).toBe('dk_alpha');
    expect(result.excluded.some((item) => item.profile.id === 'dk_delta')).toBe(true);
  });
});
