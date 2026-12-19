'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, api, streamChat } from '@/lib/api';
import { newId } from '@/lib/guest-store';
import { assessLocalDisclosure } from '@/lib/confidentiality';
import { deterministicCreatorAnswer } from '@/lib/brand';
import { estimateTextTokens } from '@/lib/context-budget';
import {
  LOCAL_MODEL_LIMITS,
  LOCAL_MODEL_PROVIDER,
  LocalContextLimitError,
  buildLocalMessages,
  deviceLabel,
  isLocalModelId,
} from '@/lib/local-inference/model-config';
import { specForModelId } from '@/lib/local-inference/inventory';
import { streamLocalChat } from '@/lib/local-inference/local-model-client';
import { LOCAL_IDLE_STATE, type LocalState } from '@/lib/local-inference/types';
import type {
  ChatMessage,
  ContextMetadata,
  ImageAttachment,
  ResponseLength,
  ResponseMode,
  SourceRef,
  WebSearchDepth,
  WebSearchFreshness,
  WebSearchMode,
  WebSearchSummary,
  WebSource,
} from '@/lib/types';

export interface WebSearchRequestOptions {
  enabled: boolean;
  mode: WebSearchMode;
  freshness: WebSearchFreshness;
  depth: WebSearchDepth;
  startDate?: string | null;
  endDate?: string | null;
}

interface UseChatOptions {
  model: string | null;
  conversationId: string | null;
  token: string | null;
  allowFallback?: boolean;
  responseMode?: ResponseMode;
  responseLength?: ResponseLength;
  webSearch?: WebSearchRequestOptions;
  projectId?: string | null;
  contextScope?: 'auto' | 'project' | 'collection' | 'global';
  collectionId?: string | null;
  useMemory?: boolean;
  onExchange?: (
    messages: ChatMessage[],
    conversationId: string | null,
    meta?: { local?: boolean; model?: string | null },
  ) => void;
}

export function useChat({
  model,
  conversationId,
  token,
  allowFallback,
  responseMode = 'balanced',
  responseLength = 'standard',
  webSearch,
  projectId = null,
  contextScope = 'auto',
  collectionId = null,
  useMemory = true,
  onExchange,
}: UseChatOptions) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [contextInfo, setContextInfo] = useState<ContextMetadata | null>(null);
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

  const appendWarning = useCallback((message: string) => {
    if (!message) return;
    setWarning((current) => {
      if (!current) return message;
      if (current.includes(message)) return current;
      return `${current} ${message}`;
    });
  }, []);

  const reset = useCallback(() => {
    runRef.current += 1;
    abortRef.current?.abort();
    setMessages([]);
    setStreaming(false);
    setError(null);
    setWarning(null);
    setContextInfo(null);
    documentIdsRef.current = [];
  }, []);

  const setConversationMessages = useCallback((next: ChatMessage[]) => {
    runRef.current += 1;
    abortRef.current?.abort();
    setMessages(next);
    setStreaming(false);
    setError(null);
    setWarning(null);
    setContextInfo(null);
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
      setContextInfo(null);
      let finalText = '';
      let finalModel: string | undefined;
      let finalProvider: string | undefined;
      let finalSources: SourceRef[] | undefined;
      let finalWebSources: WebSource[] | undefined;
      let finalWebSearch: WebSearchSummary | null | undefined;
      let finalRetrievalScope: string | undefined;
      let finalRetrievalMetadata: Record<string, unknown> | null | undefined;
      let finalIncomplete = false;
      let finalCompletionStatus: string | undefined;
      let finalFinishReason: string | null | undefined;
      let done = false;
      let newConversationId: string | null = null;

      const requestId = newId();
      if (!isLocalRequest) requestRef.current = requestId;

      if (isLocalRequest) {
        // Local mode never calls the Render chat endpoint.
        const latestLocalMessage = [...history].reverse().find((item) => item.content.trim());
        // Deterministic creator answers run before the local worker, search or network.
        const creatorAnswer = deterministicCreatorAnswer(latestLocalMessage?.content ?? '');
        if (creatorAnswer) {
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId
                ? {
                    ...item,
                    content: creatorAnswer,
                    model: localSpec?.displayName ?? 'Delta · local lightweight',
                    provider: LOCAL_MODEL_PROVIDER,
                    completionStatus: 'completed',
                    finishReason: 'stop',
                    createdAt: Date.now(),
                  }
                : item,
            ),
          );
          setStreaming(false);
          return;
        }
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
        const disclosure = assessLocalDisclosure(latestLocalMessage?.content ?? '');
        if (disclosure.refused) {
          // Local model has no server secrets, but the same refusal behavior
          // applies; no worker or network request is made.
          const refusal = disclosure.message ?? '';
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId
                ? {
                    ...item,
                    content: refusal,
                    model: localSpec.displayName,
                    provider: LOCAL_MODEL_PROVIDER,
                    completionStatus: 'completed',
                    finishReason: 'stop',
                    createdAt: Date.now(),
                  }
                : item,
            ),
          );
          setStreaming(false);
          return;
        }
        if (documentIds.length > 0) {
          setWarning(
            'dk_delta is a lightweight local model without document retrieval. Document text was not sent to it.',
          );
        }
        if (history.some((item) => item.images?.length)) {
          const message =
            'The local model is text-only. Remove images or choose a hosted vision model.';
          setError(message);
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId ? { ...item, error: message } : item,
            ),
          );
          setStreaming(false);
          return;
        }
        // Optional web research for dk_delta: the backend retrieves real
        // evidence text, but final generation stays in this browser.
        let localWebContext: string | undefined;
        let localWebSources: WebSource[] | undefined;
        let localWebSummary: WebSearchSummary | null = null;
        const localWebMode: 'manual' | 'automatic' | null =
          webSearch && webSearch.mode !== 'off'
            ? webSearch.mode === 'automatic'
              ? 'automatic'
              : webSearch.enabled
                ? 'manual'
                : null
            : null;
        if (localWebMode && latestLocalMessage) {
          const setStage = (stage: string) => {
            if (runRef.current !== runId) return;
            setMessages((current) =>
              current.map((item) =>
                item.id === assistantId ? { ...item, researchStage: stage } : item,
              ),
            );
          };
          setStage('searching_web');
          try {
            const webResponse = await api.webContext(
              {
                query: latestLocalMessage.content.trim(),
                mode: localWebMode,
                freshness: webSearch?.freshness ?? 'any',
                depth: webSearch?.depth ?? 'standard',
                start_date: webSearch?.startDate || null,
                end_date: webSearch?.endDate || null,
                request_id: requestId,
              },
              token,
              controller.signal,
            );
            if (runRef.current !== runId) return;
            if (webResponse.status === 'refused') {
              const refusal = webResponse.message || 'Confidential request refused.';
              setMessages((current) =>
                current.map((item) =>
                  item.id === assistantId
                    ? {
                        ...item,
                        content: refusal,
                        model: localSpec.displayName,
                        provider: LOCAL_MODEL_PROVIDER,
                        completionStatus: 'completed',
                        finishReason: 'stop',
                        createdAt: Date.now(),
                      }
                    : item,
                ),
              );
              setStreaming(false);
              return;
            }
            localWebSummary = {
              status: webResponse.status,
              mode: webResponse.mode,
              depth: webResponse.depth,
              freshness: webResponse.freshness,
              news: webResponse.news,
              provider: webResponse.provider,
              queries: webResponse.queries,
              sources_used: webResponse.sources.filter((source) => source.used !== false).length,
              sources_total: webResponse.sources.length,
              excluded_sources: webResponse.excluded_sources,
              context_tokens: webResponse.context_tokens,
              context_chars: webResponse.context_chars,
              usage: webResponse.usage,
              error_code: webResponse.error_code,
              message: webResponse.message,
            };
            localWebSources = webResponse.sources;
            if (webResponse.status === 'ok' && webResponse.context_text) {
              localWebContext = webResponse.context_text;
            } else if (webResponse.status !== 'not_needed' && webResponse.status !== 'off') {
              appendWarning(
                webResponse.limitation ||
                  webResponse.message ||
                  'Web search did not provide usable sources. The local model answers from its existing knowledge only.',
              );
            }
            setStage('preparing_context');
            if (runRef.current === runId) {
              setMessages((current) =>
                current.map((item) =>
                  item.id === assistantId
                    ? { ...item, webSources: localWebSources, webSearch: localWebSummary }
                    : item,
                ),
              );
            }
          } catch (cause) {
            if (controller.signal.aborted) {
              if (runRef.current === runId) setStreaming(false);
              return;
            }
            appendWarning(
              (cause as Error).message ||
                'Web search failed. The local model answers from its existing knowledge only.',
            );
          }
        }
        let localMessages;
        try {
          localMessages = buildLocalMessages(history, undefined, localWebContext);
        } catch (cause) {
          if (cause instanceof LocalContextLimitError && localWebContext) {
            // Honest limitation: the retrieved web context did not fit the
            // small local budget. Retry without it; never switch to hosted.
            localWebContext = undefined;
            appendWarning(
              "The retrieved web context did not fit dk_delta's 6,000-character input budget. The local model answered from its existing knowledge only.",
            );
            localWebSources = localWebSources?.map((source) => ({
              ...source,
              used: false,
              excluded_reason: 'context_budget',
            }));
            localWebSummary = localWebSummary
              ? { ...localWebSummary, status: 'context_too_large' }
              : localWebSummary;
            if (runRef.current === runId) {
              setMessages((current) =>
                current.map((item) =>
                  item.id === assistantId
                    ? { ...item, webSources: localWebSources, webSearch: localWebSummary }
                    : item,
                ),
              );
            }
            try {
              localMessages = buildLocalMessages(history);
            } catch (retryCause) {
              const message =
                retryCause instanceof LocalContextLimitError
                  ? retryCause.message
                  : 'The local model input could not be prepared.';
              setError(message);
              setMessages((current) =>
                current.map((item) =>
                  item.id === assistantId ? { ...item, error: message } : item,
                ),
              );
              setStreaming(false);
              return;
            }
          } else {
            const message =
              cause instanceof LocalContextLimitError
                ? cause.message
                : 'The local model input could not be prepared.';
            setError(message);
            setMessages((current) =>
              current.map((item) =>
                item.id === assistantId ? { ...item, error: message } : item,
              ),
            );
            setStreaming(false);
            return;
          }
        }
        const latestLocal = latestLocalMessage;
        if (
          latestLocal &&
          estimateTextTokens(latestLocal.content.trim()) +
            LOCAL_MODEL_LIMITS.maxNewTokens +
            512 >
            LOCAL_MODEL_LIMITS.contextWindow
        ) {
          const message =
            'This message is too large for dk_delta\'s lightweight 4K context and 256 output tokens. It was not truncated and is not sent. Shorten it or choose a hosted model such as dk_beta.';
          setError(message);
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId ? { ...item, error: message } : item,
            ),
          );
          setStreaming(false);
          return;
        }
        const nonEmptyHistory = history.filter((item) => item.content.trim()).length;
        const includedTurns = localMessages.filter((item) => item.role !== 'system').length;
        if (includedTurns < nonEmptyHistory) {
          appendWarning(
            `Earlier messages were omitted to fit dk_delta's limits (${LOCAL_MODEL_LIMITS.maxContextMessages} messages and ${LOCAL_MODEL_LIMITS.maxContextCharacters.toLocaleString()} characters). The current message was not changed.`,
          );
        }
        if (localWebContext && runRef.current === runId) {
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId ? { ...item, researchStage: 'generating_answer' } : item,
            ),
          );
        }
        const result = await streamLocalChat({
          messages: localMessages,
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
          finalWebSources = localWebSources;
          finalWebSearch = localWebSummary;
          setMessages((current) =>
            current.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    content: finalText,
                    model: finalModel,
                    provider: finalProvider,
                    webSources: localWebSources,
                    webSearch: localWebSummary,
                    researchStage: localWebContext ? 'completed' : undefined,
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
            projectId,
            contextScope,
            collectionId,
            useMemory,
            allowFallback,
            responseMode,
            responseLength,
            webSearch: Boolean(webSearch?.enabled),
            webSearchMode: webSearch?.mode ?? null,
            webSearchFreshness: webSearch?.freshness ?? 'any',
            webSearchDepth: webSearch?.depth ?? 'standard',
            webSearchStartDate: webSearch?.startDate || null,
            webSearchEndDate: webSearch?.endDate || null,
            signal: controller.signal,
          },
          {
            onMeta: (meta) => {
              finalModel = meta.model;
              finalProvider = meta.provider;
              if (meta.context) setContextInfo(meta.context);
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
                appendWarning(
                  meta.context.notice ||
                    `Earlier messages were omitted to fit the model context (${meta.context.dropped} messages). The current message was not changed.`,
                );
              }
              if (meta.retrieval_scope && runRef.current === runId) {
                finalRetrievalScope = meta.retrieval_scope;
                setMessages((current) =>
                  current.map((message) =>
                    message.id === assistantId
                      ? { ...message, retrievalScope: meta.retrieval_scope }
                      : message,
                  ),
                );
              }
              if (meta.web_search && runRef.current === runId) {
                setMessages((current) =>
                  current.map((message) =>
                    message.id === assistantId
                      ? { ...message, webSearch: meta.web_search ?? null }
                      : message,
                  ),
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
            onSources: (sources, _retrieval, metadata, scope) => {
              finalSources = sources.length ? sources : undefined;
              finalRetrievalMetadata = metadata && Object.keys(metadata).length ? metadata : null;
              if (scope) finalRetrievalScope = scope;
              if (runRef.current === runId) {
                setMessages((current) =>
                  current.map((message) =>
                    message.id === assistantId
                      ? {
                          ...message,
                          sources: finalSources,
                          retrievalMetadata: finalRetrievalMetadata,
                          retrievalScope: finalRetrievalScope,
                        }
                      : message,
                  ),
                );
              }
            },
            onResearch: (data) => {
              if (runRef.current !== runId) return;
              setMessages((current) =>
                current.map((message) =>
                  message.id === assistantId
                    ? { ...message, researchStage: data.stage }
                    : message,
                ),
              );
            },
            onWebSources: (sources, webSearchSummary) => {
              finalWebSources = sources.length ? sources : undefined;
              finalWebSearch = webSearchSummary;
              if (runRef.current !== runId) return;
              setMessages((current) =>
                current.map((message) =>
                  message.id === assistantId
                    ? {
                        ...message,
                        webSources: finalWebSources,
                        webSearch: webSearchSummary,
                      }
                    : message,
                ),
              );
            },
            onWarning: (message) => {
              if (runRef.current === runId) appendWarning(message);
            },
            onDone: (data) => {
              done = true;
              finalText = data.text || finalText;
              finalWebSearch = data.web_search ?? finalWebSearch;
              finalIncomplete = Boolean(data.incomplete);
              finalCompletionStatus = data.completion_status;
              finalFinishReason = data.finish_reason ?? null;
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
                        retrievalMetadata: finalRetrievalMetadata,
                        retrievalScope: finalRetrievalScope,
                        webSources: finalWebSources,
                        webSearch: finalWebSearch ?? null,
                        researchStage: finalWebSearch ? 'completed' : message.researchStage,
                        incomplete: finalIncomplete,
                        completionStatus: finalCompletionStatus,
                        finishReason: finalFinishReason,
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
            retrievalMetadata: finalRetrievalMetadata,
            retrievalScope: finalRetrievalScope,
            webSources: finalWebSources,
            webSearch: finalWebSearch ?? null,
            incomplete: finalIncomplete,
            completionStatus: finalCompletionStatus,
            finishReason: finalFinishReason,
            createdAt: Date.now(),
          },
        ];
        onExchangeRef.current?.(finalMessages, newConversationId, {
          local: isLocalRequest,
          model: activeModel,
        });
      }
    },
    [
      allowFallback,
      appendWarning,
      collectionId,
      contextScope,
      conversationId,
      model,
      projectId,
      responseLength,
      responseMode,
      token,
      useMemory,
      webSearch,
    ],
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
    setMessages((current) => {
      let lastAssistant = -1;
      for (let index = current.length - 1; index >= 0; index -= 1) {
        if (current[index].role === 'assistant') {
          lastAssistant = index;
          break;
        }
      }
      if (lastAssistant === -1) return current;
      return current.map((message, index) =>
        index === lastAssistant
          ? {
              ...message,
              completionStatus: 'cancelled',
              incomplete: true,
              finishReason: 'cancelled',
            }
          : message,
      );
    });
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
    contextInfo,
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
