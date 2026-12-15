'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, api, streamChat } from '@/lib/api';
import { newId } from '@/lib/guest-store';
import {
  LOCAL_MODEL_PROVIDER,
  buildLocalMessages,
  deviceLabel,
  isLocalModelId,
} from '@/lib/local-inference/model-config';
import { specForModelId } from '@/lib/local-inference/inventory';
import { streamLocalChat } from '@/lib/local-inference/local-model-client';
import { LOCAL_IDLE_STATE, type LocalState } from '@/lib/local-inference/types';
import type { ChatMessage, ImageAttachment, SourceRef } from '@/lib/types';

interface UseChatOptions {
  model: string | null;
  conversationId: string | null;
  token: string | null;
  allowFallback?: boolean;
  onExchange?: (
    messages: ChatMessage[],
    conversationId: string | null,
    meta?: { local?: boolean; model?: string | null },
  ) => void;
}

export function useChat({ model, conversationId, token, allowFallback, onExchange }: UseChatOptions) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [localState, setLocalState] = useState<LocalState>(LOCAL_IDLE_STATE);
  const abortRef = useRef<AbortController | null>(null);
  const requestRef = useRef<string | null>(null);
  const runRef = useRef(0);
  const messagesRef = useRef<ChatMessage[]>([]);
  const onExchangeRef = useRef(onExchange);
  const documentIdsRef = useRef<string[]>([]);
  const localRunRef = useRef(false);
  // eslint-disable-next-line react-hooks/refs -- latest-ref pattern: streaming effects read the most recent callback without re-subscribing
  onExchangeRef.current = onExchange;

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const reset = useCallback(() => {
    runRef.current += 1;
    abortRef.current?.abort();
    setMessages([]);
    setStreaming(false);
    setError(null);
    setWarning(null);
    documentIdsRef.current = [];
  }, []);

  const setConversationMessages = useCallback((next: ChatMessage[]) => {
    runRef.current += 1;
    abortRef.current?.abort();
    setMessages(next);
    setStreaming(false);
    setError(null);
    setWarning(null);
    documentIdsRef.current = [];
  }, []);

  const run = useCallback(
    async (
      history: ChatMessage[],
      assistantId: string,
      documentIds: string[],
      modelOverride?: string | null,
    ) => {
      const runId = ++runRef.current;
      const controller = new AbortController();
      abortRef.current = controller;
      documentIdsRef.current = documentIds;
      // An auto-selected model is passed as an override so the request that
      // triggered it actually executes with that model, not the previous one.
      const activeModel = modelOverride ?? model;
      const isLocalRequest = isLocalModelId(activeModel);
      const localSpec = isLocalRequest ? specForModelId(activeModel) : null;
      localRunRef.current = isLocalRequest;
      setStreaming(true);
      setError(null);
      setWarning(null);
      let finalText = '';
      let finalModel: string | undefined;
      let finalProvider: string | undefined;
      let finalSources: SourceRef[] | undefined;
      let done = false;
      let newConversationId: string | null = null;

      const requestId = newId();
      if (!isLocalRequest) requestRef.current = requestId;

      if (isLocalRequest) {
        // Local mode never calls the Render chat endpoint.
        if (!localSpec) {
          const message =
            'This local model is not installed. Open Local Models to install it, or choose another model.';
          setError(message);
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId ? { ...item, error: message } : item,
            ),
          );
          setStreaming(false);
          return;
        }
        if (documentIds.length > 0) {
          setWarning('The local model is text-only. Document text was not sent to it.');
        }
        if (history.some((item) => item.images?.length)) {
          const message = 'The local model is text-only. Remove images or choose a hosted vision model.';
          setError(message);
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId ? { ...item, error: message } : item,
            ),
          );
          setStreaming(false);
          return;
        }
        const result = await streamLocalChat({
          messages: buildLocalMessages(history),
          model: localSpec,
          maxNewTokens: localSpec.maxNewTokens,
          signal: controller.signal,
          onState: (state) => {
            if (runRef.current === runId) setLocalState(state);
          },
          onDelta: (text) => {
            finalText += text;
            if (runRef.current !== runId) return;
            setMessages((current) =>
              current.map((message) =>
                message.id === assistantId
                  ? {
                      ...message,
                      content: message.content + text,
                      model: localSpec.displayName,
                      provider: LOCAL_MODEL_PROVIDER,
                    }
                  : message,
              ),
            );
          },
        });

        if (runRef.current !== runId) return;
        finalModel = localSpec.displayName;
        finalProvider = LOCAL_MODEL_PROVIDER;
        if (result.error) {
          setError(result.error);
          setMessages((current) =>
            current.map((message) =>
              message.id === assistantId
                ? { ...message, error: result.error ?? undefined, content: message.content || '' }
                : message,
            ),
          );
        } else {
          finalText = result.text || finalText;
          done = true;
          setMessages((current) =>
            current.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    content: finalText,
                    model: finalModel,
                    provider: finalProvider,
                    createdAt: Date.now(),
                  }
                : message,
            ),
          );
        }
      } else {
        await streamChat(
          {
            messages: history.map(({ role, content, images }) => ({ role, content, images })),
            model: activeModel,
            conversationId,
            requestId,
            token,
            documentIds,
            allowFallback,
            signal: controller.signal,
          },
          {
            onMeta: (meta) => {
              finalModel = meta.model;
              finalProvider = meta.provider;
              if (runRef.current === runId) {
                setMessages((current) =>
                  current.map((message) =>
                    message.id === assistantId
                      ? {
                          ...message,
                          model: meta.model,
                          provider: meta.provider,
                          providerModel: meta.provider_model,
                          task: meta.task,
                        }
                      : message,
                  ),
                );
              }
              if (meta.context?.truncated && runRef.current === runId) {
                setWarning(
                  `Earlier messages were omitted to fit the model context (${meta.context.dropped} turns).`,
                );
              }
              if (meta.provider && runRef.current === runId) {
                setMessages((current) =>
                  current.map((message) =>
                    message.id === assistantId
                      ? { ...message, model: meta.model, provider: meta.provider }
                      : message,
                  ),
                );
              }
            },
            onDelta: (text) => {
              finalText += text;
              if (runRef.current !== runId) return;
              setMessages((current) =>
                current.map((message) =>
                  message.id === assistantId
                    ? {
                        ...message,
                        content: message.content + text,
                        model: finalModel,
                        provider: finalProvider,
                      }
                    : message,
                ),
              );
            },
            onProvider: (provider) => {
              finalProvider = provider.provider;
              finalModel = provider.model;
              if (runRef.current === runId) {
                setMessages((current) =>
                  current.map((message) =>
                    message.id === assistantId
                      ? { ...message, provider: provider.provider, model: provider.model }
                      : message,
                  ),
                );
              }
            },
            onSources: (sources) => {
              finalSources = sources.length ? sources : undefined;
              if (runRef.current === runId) {
                setMessages((current) =>
                  current.map((message) =>
                    message.id === assistantId ? { ...message, sources: finalSources } : message,
                  ),
                );
              }
            },
            onWarning: (message) => {
              if (runRef.current === runId) setWarning(message);
            },
            onDone: (data) => {
              done = true;
              finalText = data.text || finalText;
              newConversationId = data.conversation_id ?? null;
              if (runRef.current !== runId) return;
              setMessages((current) =>
                current.map((message) =>
                  message.id === assistantId
                    ? {
                        ...message,
                        content: finalText,
                        model: data.model || finalModel,
                        provider: data.provider || finalProvider,
                        providerModel: data.provider_model || message.providerModel,
                        durationMs: data.duration_ms,
                        sources: finalSources,
                        createdAt: Date.now(),
                      }
                    : message,
                ),
              );
            },
            onError: (streamError: ApiError) => {
              if (runRef.current !== runId) return;
              setError(streamError.message);
              setMessages((current) =>
                current.map((message) =>
                  message.id === assistantId
                    ? { ...message, error: streamError.message, content: message.content || '' }
                    : message,
                ),
              );
            },
          },
        );
      }

      if (runRef.current !== runId) return;
      setStreaming(false);
      abortRef.current = null;
      requestRef.current = null;
      if (done && finalText.trim()) {
        const finalMessages = [
          ...history,
          {
            id: assistantId,
            role: 'assistant' as const,
            content: finalText,
            model: finalModel,
            provider: finalProvider,
            sources: finalSources,
            createdAt: Date.now(),
          },
        ];
        onExchangeRef.current?.(finalMessages, newConversationId, {
          local: isLocalRequest,
          model: activeModel,
        });
      }
    },
    [allowFallback, conversationId, model, token],
  );

        const send = useCallback(
    (
      content: string,
      images?: ImageAttachment[],
      documentIds?: string[],
      modelOverride?: string | null,
    ) => {
      if (streaming) return;
      const text = content.trim();
      if (!text && !images?.length) return;
      const userMessage: ChatMessage = {
        id: newId(),
        role: 'user',
        content: text,
        images,
        createdAt: Date.now(),
      };
      const assistantId = newId();
      const history = [...messagesRef.current, userMessage];
      setMessages([...history, { id: assistantId, role: 'assistant', content: '', createdAt: Date.now() }]);
      void run(history, assistantId, documentIds ?? [], modelOverride);
    },
    [run, streaming],
  );

  const regenerate = useCallback(() => {
    if (streaming) return;
    const history = [...messagesRef.current];
    while (history.length && history[history.length - 1].role === 'assistant') history.pop();
    if (!history.length || history[history.length - 1].role !== 'user') return;
    const assistantId = newId();
    setMessages([...history, { id: assistantId, role: 'assistant', content: '', createdAt: Date.now() }]);
    void run(history, assistantId, documentIdsRef.current);
  }, [run, streaming]);

  const editAndResend = useCallback(
    (messageId: string, content: string) => {
      if (streaming) return;
      const index = messagesRef.current.findIndex((message) => message.id === messageId);
      if (index === -1) return;
      const original = messagesRef.current[index];
      const history = [
        ...messagesRef.current.slice(0, index),
        { ...original, content: content.trim(), createdAt: Date.now() },
      ];
      if (!content.trim() && !original.images?.length) return;
      const assistantId = newId();
      setMessages([...history, { id: assistantId, role: 'assistant', content: '', createdAt: Date.now() }]);
      void run(history, assistantId, documentIdsRef.current);
    },
    [run, streaming],
  );

  const stop = useCallback(async () => {
    const requestId = requestRef.current;
    if (requestId && !localRunRef.current) {
      // Ask the backend to cancel the upstream request, then close the stream.
      await Promise.race([
        api.stop(requestId, token).catch(() => undefined),
        new Promise((resolve) => setTimeout(resolve, 800)),
      ]);
    }
    abortRef.current?.abort();
    abortRef.current = null;
    requestRef.current = null;
    runRef.current += 1;
    setStreaming(false);
    if (localRunRef.current) {
      setLocalState((current) =>
        current.status === 'generating' ? { ...current, status: 'ready', progress: 1 } : current,
      );
    }
  }, [token]);

  return {
    messages,
    streaming,
    error,
    warning,
    local: localState,
    localDeviceLabel: deviceLabel(localState.device),
    send,
    stop: () => void stop(),
    regenerate,
    editAndResend,
    reset,
    setMessages: setConversationMessages,
    setError,
    setWarning,
  };
}
