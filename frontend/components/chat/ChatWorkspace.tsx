'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Download, FileText, Image as ImageIcon, Menu, Plus } from 'lucide-react';
import { Sidebar } from './Sidebar';
import { ChatMessage } from './ChatMessage';
import { Composer } from './Composer';
import { ModelIntelligencePanel } from './ModelIntelligence';
import { EmptyState } from './EmptyState';
import { DocumentPanel } from './DocumentPanel';
import { Dialog, ConfirmDialog } from '@/components/shared/Dialog';
import { useAuth } from '@/hooks/useAuth';
import { useChat } from '@/hooks/useChat';
import { useSettings } from '@/hooks/useSettings';
import { api } from '@/lib/api';
import { phase11Api } from '@/lib/phase11-api';
import {
  DK_DELTA_ID,
  DK_DELTA_MODEL_INFO,
  LOCAL_MODEL_ID,
  deviceLabel,
  isLocalModelId,
  restoreModelId,
} from '@/lib/local-inference/model-config';
import type { AudioModelInfo } from '@/lib/audio';
import { disposeLocalModelClient } from '@/lib/local-inference/local-model-client';
import {
  installedModelInfos,
  loadInstalls,
  saveInstalls,
  touchInstall,
  type LocalInstall,
} from '@/lib/local-inference/inventory';
import {
  deriveTitle,
  loadConversations,
  newId,
  removeConversation,
  renameConversation as renameGuest,
  saveConversations,
  upsertConversation,
  type GuestConversation,
} from '@/lib/guest-store';
import type {
  ChatMessage as ChatMessageType,
  ConversationSummary,
  DocumentIngestResult,
  DocumentSummary,
  ModelInfo,
  PublicConfig,
  SourceRef,
} from '@/lib/types';
import type { ProjectCollectionSummary } from '@/lib/phase11';

type ContextScope = 'auto' | 'project' | 'collection' | 'global';
import {
  DEFAULT_TASK,
  latestThroughput,
  loadBenchmarks,
  mayAutoSelect,
  recommendModels,
  suggestTask,
  taskOption,
  type CostPreference,
  type ExecutionPreference,
  type TaskId,
} from '@/lib/orchestration';
import { detectDeviceCapabilities, type DeviceCapabilities } from '@/lib/local-inference/device';
import type { WebSearchRequestOptions } from '@/hooks/useChat';

function mapRemoteMessages(
  messages: {
    id: string;
    role: string;
    content: string;
    model?: string | null;
    attachments?: {
      type?: string;
      mime?: string;
      url?: string;
      path?: string;
      id?: string;
      title?: string;
      domain?: string;
      published_date?: string | null;
      retrieved_at?: string | null;
            description?: string;
      relevance?: number | null;
      used?: boolean;
      excluded_reason?: string | null;
      document_id?: string;
      filename?: string;
      page?: number;
      chunk_index?: number;
      retrieval?: string;
      score?: number;
      snippet?: string;
      collection?: string | null;
    }[] | null;
    created_at?: string;
  }[],
): ChatMessageType[] {
  return messages.map((message) => ({
    id: message.id,
    role: message.role === 'assistant' ? 'assistant' : 'user',
    content: message.content,
    model: message.model ?? undefined,
    images: (message.attachments ?? [])
      .filter((item) => item.type !== 'web_source' && item.url && item.mime)
      .map((item) => ({ mime: item.mime as string, data: '', url: item.url, path: item.path })),
    sources: (message.attachments ?? [])
      .filter((item) => item.type === 'document_source' && item.document_id)
      .map((item) => ({
        document_id: item.document_id as string,
        filename: item.filename || 'Document',
        page: item.page ?? 1,
        chunk_index: item.chunk_index,
        retrieval: item.retrieval,
        score: item.score,
        snippet: item.snippet,
        collection: item.collection ?? null,
      })) as SourceRef[],
    webSources: (message.attachments ?? [])
      .filter((item) => item.type === 'web_source' && item.url)
      .map((item) => ({
        id: item.id ?? item.url ?? '',
        title: item.title ?? item.domain ?? 'Source',
        url: item.url as string,
        domain: item.domain ?? '',
        published_date: item.published_date ?? null,
        retrieved_at: item.retrieved_at ?? null,
        description: item.description ?? '',
        relevance: item.relevance ?? null,
        used: item.used ?? true,
        excluded_reason: item.excluded_reason ?? null,
      })),
    createdAt: message.created_at ? Date.parse(message.created_at) : Date.now(),
  }));
}

function download(name: string, content: string, type: string) {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function ChatWorkspace() {
  const { user, token, enabled: authEnabled, signIn, signUp, signOut } = useAuth();
  const { settings, update } = useSettings();
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [model, setModel] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [documentOpen, setDocumentOpen] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ConversationSummary | null>(null);
  const [authOpen, setAuthOpen] = useState(false);
  const [authMode, setAuthMode] = useState<'signin' | 'signup'>('signin');
  const [authEmail, setAuthEmail] = useState('');
  const [authPassword, setAuthPassword] = useState('');
  const [authMessage, setAuthMessage] = useState<string | null>(null);
  const [authBusy, setAuthBusy] = useState(false);
  const [promptSeed, setPromptSeed] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    const seed = new URLSearchParams(window.location.search).get('prompt');
    return seed ? seed.slice(0, 8000) : null;
  });
  const [projectId] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    return new URLSearchParams(window.location.search).get('project');
  });
  const [projectName, setProjectName] = useState<string | null>(null);
  const [projectCollections, setProjectCollections] = useState<ProjectCollectionSummary[]>([]);
  const [ownedCollections, setOwnedCollections] = useState<
    { id: string; name: string; document_count?: number }[]
  >([]);
  const [contextScope, setContextScope] = useState<ContextScope>(projectId ? 'project' : 'global');
  const [collectionId, setCollectionId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [exportOpen, setExportOpen] = useState(false);
  const [localNotice, setLocalNotice] = useState<string | null>(null);
  const [localInstalls, setLocalInstalls] = useState<LocalInstall[]>([]);
  const [orchestrationTask, setOrchestrationTask] = useState<TaskId>(() =>
    taskOption(settings.orchestrationDefaultTask).id,
  );
  const [orchestrationTouched, setOrchestrationTouched] = useState(false);
  const [deviceCapabilities, setDeviceCapabilities] = useState<DeviceCapabilities | null>(null);
  const [autoNotice, setAutoNotice] = useState<string | null>(null);
  const [audioModels, setAudioModels] = useState<AudioModelInfo[]>([]);
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const [speechNotice, setSpeechNotice] = useState<string | null>(null);
  const orchestrationTaskRef = useRef<TaskId>(DEFAULT_TASK);
  const manualModelRef = useRef<string | null>(null);
  const speechAudioRef = useRef<HTMLAudioElement | null>(null);
  const speechUrlRef = useRef<string | null>(null);
  const [userManuallyChoseModel, setUserManuallyChoseModel] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const atBottomRef = useRef(true);
  const programmaticTopRef = useRef<number | null>(null);
  const hasMessagesRef = useRef(false);
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);
  const guestRef = useRef<GuestConversation[]>([]);

  const remoteHistory = Boolean(token && config?.persistence_enabled);
  const localMode = isLocalModelId(model);

  // The legacy Qwen model and installed browser models are appended to the
  // backend registry, never replace it.
  const modelOptions = useMemo(() => {
    const installed = installedModelInfos(localInstalls);
    const local = [DK_DELTA_MODEL_INFO, ...installed];
    const cloud = models.filter((item) => !local.some((entry) => entry.id === item.id));
    return [...cloud, ...local];
  }, [models, localInstalls]);

  const transcriptionModel = useMemo(() => {
    const available = audioModels.filter((item) => item.task === 'transcription' && item.available);
    return (
      available.find((item) => item.id === settings.audioDefaultTranscriptionModel) ??
      available[0] ??
      null
    );
  }, [audioModels, settings.audioDefaultTranscriptionModel]);

  const speechModel = useMemo(() => {
    const available = audioModels.filter((item) => item.task === 'speech' && item.available);
    return (
      available.find((item) => item.id === settings.audioDefaultSpeechModel) ??
      available[0] ??
      null
    );
  }, [audioModels, settings.audioDefaultSpeechModel]);

  // Leaving local mode frees the worker and any GPU memory. The downloaded
  // weights stay in the browser cache for the next visit.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read device-local installs after mount
    setLocalInstalls(loadInstalls());
    try {
      const draft = window.sessionStorage.getItem('emberline.audioDraft');
      if (draft) {
        window.sessionStorage.removeItem('emberline.audioDraft');
        setPromptSeed(draft);
      }
    } catch {
      /* storage can be blocked */
    }
  }, []);

  useEffect(() => {
    let active = true;
    api
      .audioModels()
      .then((data) => {
        if (active) setAudioModels(data.models);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    return () => {
      speechAudioRef.current?.pause();
      if (speechUrlRef.current) URL.revokeObjectURL(speechUrlRef.current);
      speechUrlRef.current = null;
    };
  }, []);

  useEffect(() => {
    // A model switch frees the previous local pipeline and GPU memory. The
    // downloaded weights stay in the browser cache for the next use.
    disposeLocalModelClient();
  }, [model]);

  useEffect(() => {
    orchestrationTaskRef.current = orchestrationTask;
  }, [orchestrationTask]);

  // Manual selection wins: the Composer select is the manual control. Once
  // the user picks a model by hand, guarded auto-selection steps aside.
  useEffect(() => {
    manualModelRef.current = null;
  }, [activeId]);

  useEffect(() => {
    let active = true;
    detectDeviceCapabilities()
      .then((capabilities) => {
        if (active) setDeviceCapabilities(capabilities);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  const recommendation = useMemo(() => {
    try {
      return recommendModels(modelOptions, {
        task: orchestrationTask,
        executionPreference: settings.orchestrationExecutionPreference as ExecutionPreference,
        costPreference: settings.orchestrationCostPreference as CostPreference,
        automaticSelection: settings.orchestrationAutomaticSelection && !settings.orchestrationRecommendationOnly,
        currentModelId: model,
        installs: localInstalls,
        device: deviceCapabilities,
        loadedLocalId: localMode && model ? model : null,
        benchmarks: latestThroughput(loadBenchmarks()),
      });
    } catch {
      // Orchestration failure must never break manual selection.
      return null;
    }
  }, [
    modelOptions,
    orchestrationTask,
    settings.orchestrationExecutionPreference,
    settings.orchestrationCostPreference,
    settings.orchestrationAutomaticSelection,
    settings.orchestrationRecommendationOnly,
    model,
    localInstalls,
    deviceCapabilities,
    localMode,
  ]);

  const changeModelManually = useCallback(
    (id: string) => {
      manualModelRef.current = id;
      setUserManuallyChoseModel(true);
      setModel(id);
      setLocalNotice(null);
      setAutoNotice(null);
      if (isLocalModelId(id)) {
        setDocuments([]);
        if (id !== LOCAL_MODEL_ID && id !== DK_DELTA_ID) {
          const next = touchInstall(loadInstalls(), id, null);
          saveInstalls(next);
          setLocalInstalls(next);
        }
      }
    },
    [],
  );

  const refreshGuest = useCallback((next: GuestConversation[]) => {
    guestRef.current = next;
    saveConversations(next);
    setConversations(
      next.map((item) => ({
        id: item.id,
        title: item.title,
        updatedAt: item.updatedAt,
        model: item.model,
        remote: false,
        messageCount: item.messages.length,
      })),
    );
  }, []);

  const loadRemoteList = useCallback(async () => {
    if (!token) return;
    try {
      const data = await api.conversations(token);
      setConversations(
        data.conversations.map((conversation) => ({ ...conversation, remote: true })),
      );
    } catch (error) {
      setModelsError((error as Error).message);
    }
  }, [token]);

  useEffect(() => {
    let active = true;
    Promise.allSettled([api.publicConfig(), api.models()]).then(([configResult, modelResult]) => {
      if (!active) return;
      if (configResult.status === 'fulfilled') setConfig(configResult.value);
      if (modelResult.status === 'fulfilled') {
        const data = modelResult.value;
        setModels(data.models);
        setModel((current) => current && data.models.some((m) => m.id === current) ? current : data.default);
        if (data.models.length === 0) {
          setModelsError(
            'No cloud model is configured on the server. Add XAI_API_KEY, GEMINI_API_KEY or GROQ_API_KEY, or set HF_TOKEN with HF_HOSTED_ENABLED=true. The local Qwen model stays available in the model list.',
          );
        }
      } else {
        setModelsError((modelResult.reason as Error)?.message || 'Could not load the model list.');
      }
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (remoteHistory) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- initial history load on mount
      void loadRemoteList();
    } else {
      const local = loadConversations();
      guestRef.current = local;
      setConversations(
        local.map((item) => ({
          id: item.id,
          title: item.title,
          updatedAt: item.updatedAt,
          model: item.model,
          remote: false,
          messageCount: item.messages.length,
        })),
      );
    }
  }, [remoteHistory, loadRemoteList]);

  const handleExchange = useCallback(
    (
      messages: ChatMessageType[],
      conversationId: string | null,
          meta?: { local?: boolean; model?: string | null },
  ) => {
      const lastUser = [...messages].reverse().find((message) => message.role === 'user');
      const title = deriveTitle(lastUser?.content || 'Image conversation');
      if (remoteHistory) {
        if (meta?.local) {
          // Local answers never reach the backend, so they cannot be synced.
          setLocalNotice('This answer ran in your browser and was not saved to your account.');
          return;
        }
        if (conversationId) setActiveId(conversationId);
        void loadRemoteList();
        return;
      }
      const id = activeId || newId();
      const conversation: GuestConversation = {
        id,
        title: activeId ? guestRef.current.find((item) => item.id === activeId)?.title || title : title,
        updatedAt: new Date().toISOString(),
        model: meta?.model ?? model,
        messages,
        remote: false,
      };
      refreshGuest(upsertConversation(guestRef.current, conversation));
      setActiveId(id);
    },
    [activeId, loadRemoteList, model, refreshGuest, remoteHistory],
  );

  const webSearchOptions = useMemo<WebSearchRequestOptions>(
    () => ({
      enabled: settings.webSearchEnabled,
      mode: settings.webSearchMode,
      freshness: settings.webSearchFreshness,
      depth: settings.webSearchDepth,
      startDate: settings.webSearchStartDate || null,
      endDate: settings.webSearchEndDate || null,
    }),
    [
      settings.webSearchEnabled,
      settings.webSearchMode,
      settings.webSearchFreshness,
      settings.webSearchDepth,
      settings.webSearchStartDate,
      settings.webSearchEndDate,
    ],
  );

  const chat = useChat({
    model,
    conversationId: activeId,
    token,
    allowFallback: settings.allowFallback,
    responseMode: settings.responseMode,
    responseLength: settings.responseLength,
    webSearch: webSearchOptions,
    projectId,
    contextScope,
    collectionId: contextScope === 'collection' ? collectionId : null,
    useMemory: true,
    onExchange: handleExchange,
  });

  useEffect(() => {
    if (!token) return;
    let active = true;
    phase11Api
      .collections(token)
      .then((data) => {
        if (!active) return;
        setOwnedCollections(
          data.collections.map((item) => ({
            id: item.id,
            name: item.name,
            document_count: item.document_ids.length,
          })),
        );
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    if (!projectId || !token) return;
    let active = true;
    phase11Api
      .project(projectId, token)
      .then((project) => {
        if (!active) return;
        setProjectName(project.name);
        setProjectCollections(project.collections || []);
        if (project.preferred_model && !userManuallyChoseModel) {
          setModel((current) =>
            current === project.preferred_model || !models.some((item) => item.id === project.preferred_model)
              ? current
              : project.preferred_model,
          );
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [projectId, token, models, userManuallyChoseModel]);

  const handleSend = useCallback(
    (text: string, images?: { mime: string; data: string; url?: string; path?: string }[]) => {
      // Optional keyword suggestion (transparent heuristic) — never overrides
      // an explicit task the user already picked in the panel.
      if (!orchestrationTouched) {
        const suggested = images?.length ? 'vision' : suggestTask(text);
        if (suggested) {
          orchestrationTaskRef.current = suggested as TaskId;
          setOrchestrationTask(suggested as TaskId);
        }
      }
      // Guarded pre-send auto-selection (opt-in only). Never mid-stream,
      // never local -> hosted, never unlabelled. The chosen id is passed as
      // an explicit override so this request executes with it.
      let effectiveModel = model;
      if (settings.orchestrationAutomaticSelection && !settings.orchestrationRecommendationOnly) {
        try {
          const next = recommendModels(modelOptions, {
            task: images?.length ? 'vision' : orchestrationTaskRef.current,
            executionPreference: settings.orchestrationExecutionPreference as ExecutionPreference,
            costPreference: settings.orchestrationCostPreference as CostPreference,
            automaticSelection: true,
            currentModelId: model,
            installs: localInstalls,
            device: deviceCapabilities,
            loadedLocalId: localMode && model ? model : null,
            benchmarks: latestThroughput(loadBenchmarks()),
          });
          const recommendedId = next.recommended?.profile.id ?? null;
          if (
            mayAutoSelect({
              automaticSelection: true,
              currentModelId: model,
              recommendedId,
              streaming: chat.streaming,
              // A manual choice always blocks automatic selection.
              userManuallyChose: manualModelRef.current !== null,
            }) &&
            recommendedId
          ) {
            const label =
              modelOptions.find((item) => item.id === recommendedId)?.label ?? recommendedId;
            effectiveModel = recommendedId;
            setModel(recommendedId);
            if (isLocalModelId(recommendedId)) setDocuments([]);
            setAutoNotice(`Automatic selection chose ${label} for this request. ${next.explanation}`);
          }
        } catch {
          // Fall through with the manual model unchanged.
        }
      }
      chat.send(text, images, documents.map((item) => item.id), effectiveModel);
      atBottomRef.current = true;
      requestAnimationFrame(() => {
        const element = scrollRef.current;
        if (element) {
          element.scrollTop = element.scrollHeight;
          programmaticTopRef.current = element.scrollTop;
        }
        setShowJumpToLatest(false);
      });
    },
    [
      chat,
      deviceCapabilities,
      documents,
      localInstalls,
      localMode,
      model,
      modelOptions,
      orchestrationTouched,
      settings.orchestrationAutomaticSelection,
      settings.orchestrationCostPreference,
      settings.orchestrationExecutionPreference,
      settings.orchestrationRecommendationOnly,
    ],
  );

  const handleTranscribeForChat = useCallback(
    async (file: Blob, filename: string): Promise<string> => {
      if (!transcriptionModel) {
        throw new Error('No hosted transcription model is configured. Add an audio provider key.');
      }
      const result = await api.transcribeAudio(
        file,
        { filename, model: transcriptionModel.id, persist: false },
        token,
      );
      return result.text;
    },
    [token, transcriptionModel],
  );

  const stopSpeaking = useCallback(() => {
    speechAudioRef.current?.pause();
    speechAudioRef.current = null;
    if (speechUrlRef.current) URL.revokeObjectURL(speechUrlRef.current);
    speechUrlRef.current = null;
    setSpeakingId(null);
  }, []);

  const speak = useCallback(
    async (text: string, messageId: string) => {
      if (speakingId === messageId) {
        stopSpeaking();
        return;
      }
      if (!speechModel) {
        setSpeechNotice('No hosted speech model is configured on this server.');
        return;
      }
      const voice =
        speechModel.voices.find((item) => item.id === settings.audioDefaultVoice)?.id ??
        speechModel.voices[0]?.id;
      const language = speechModel.languages.includes('en')
        ? 'en'
        : speechModel.languages[0] ?? null;
      setSpeechNotice(null);
      setSpeakingId(messageId);
      try {
        const result = await api.synthesizeSpeech(
          {
            text: text.slice(0, speechModel.max_text_chars ?? 8000),
            model: speechModel.id,
            voice: voice ?? null,
            language,
            output_format: 'wav',
          },
          token,
        );
        stopSpeaking();
        const url = URL.createObjectURL(result.blob);
        speechUrlRef.current = url;
        const audio = new Audio(url);
        speechAudioRef.current = audio;
        audio.onended = stopSpeaking;
        audio.onerror = () => {
          setSpeechNotice('The generated audio could not be played.');
          stopSpeaking();
        };
        setSpeakingId(messageId);
        await audio.play().catch(() => {
          setSpeechNotice('The browser blocked audio playback. Use the Audio workspace player.');
          stopSpeaking();
        });
      } catch (cause) {
        setSpeechNotice((cause as Error).message);
        setSpeakingId(null);
      }
    },
    [
      settings.audioDefaultVoice,
      speechModel,
      speakingId,
      stopSpeaking,
      token,
    ],
  );

  const currentTitle = useMemo(() => {
    if (!activeId) return 'New conversation';
    return conversations.find((conversation) => conversation.id === activeId)?.title || 'Conversation';
  }, [activeId, conversations]);

  const pinToBottom = useCallback((element: HTMLDivElement) => {
    const target = element.scrollHeight - element.clientHeight;
    if (Math.abs(element.scrollTop - target) > 1) {
      element.scrollTop = element.scrollHeight;
      programmaticTopRef.current = element.scrollTop;
    }
  }, []);

  const scrollToLatest = useCallback(() => {
    const element = scrollRef.current;
    if (!element) return;
    element.scrollTop = element.scrollHeight;
    programmaticTopRef.current = element.scrollTop;
    atBottomRef.current = true;
    setShowJumpToLatest(false);
  }, []);

  const handleScroll = useCallback(() => {
    const element = scrollRef.current;
    if (!element) return;
    // Ignore the scroll event produced by our own bottom pin. The content can
    // grow before that event runs, so position alone cannot tell user intent.
    if (programmaticTopRef.current !== null) {
      const matches = Math.abs(element.scrollTop - programmaticTopRef.current) <= 1;
      programmaticTopRef.current = null;
      if (matches) return;
    }
    const distance = element.scrollHeight - element.scrollTop - element.clientHeight;
    const atBottom = distance < 120;
    atBottomRef.current = atBottom;
    setShowJumpToLatest(!atBottom);
  }, []);

  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    hasMessagesRef.current = chat.messages.length > 0;
    if (chat.messages.length === 0) {
      // The empty state starts at the top; it is taller than the viewport on
      // short screens and must not open scrolled to the bottom.
      atBottomRef.current = true;
      if (element.scrollTop !== 0) {
        element.scrollTop = 0;
        programmaticTopRef.current = element.scrollTop;
      }
      return;
    }
    if (atBottomRef.current) {
      pinToBottom(element);
      setShowJumpToLatest(false);
    } else {
      setShowJumpToLatest(true);
    }
  }, [chat.messages, chat.streaming, pinToBottom]);

  // Keep the view pinned to the bottom on resize when already there.
  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    const observer = new ResizeObserver(() => {
      if (atBottomRef.current && hasMessagesRef.current) pinToBottom(element);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [pinToBottom]);

  const newChat = () => {
    chat.reset();
    setActiveId(null);
    setSidebarOpen(false);
    setDocumentOpen(false);
    setShowJumpToLatest(false);
    setDocuments([]);
  };

  const attachDocument = (document: DocumentIngestResult) => {
    setDocuments((current) =>
      current.some((item) => item.id === document.id)
        ? current
        : [...current, document].slice(0, 6),
    );
  };

  const restoreConversationModel = (candidate?: string | null) => {
    const restored = restoreModelId(candidate, modelOptions);
    if (restored) setModel(restored);
  };

  const selectConversation = async (id: string) => {
    setSidebarOpen(false);
    // Attachments belong to one conversation and never follow the user to another.
    setDocuments([]);
    setLoadingConversation(true);
    try {
      if (remoteHistory && token) {
        const detail = await api.conversation(id, token);
        chat.setMessages(mapRemoteMessages(detail.messages));
        restoreConversationModel(detail.model);
        setActiveId(id);
      } else {
        const found = guestRef.current.find((item) => item.id === id);
        if (found) {
          chat.setMessages(found.messages);
          restoreConversationModel(found.model);
          setActiveId(id);
        }
      }
    } catch (error) {
      setModelsError((error as Error).message);
    } finally {
      setLoadingConversation(false);
    }
  };

  const rename = async (id: string, title: string) => {
    const clean = title.trim();
    if (!clean) return;
    if (remoteHistory && token) {
      try {
        await api.renameConversation(id, clean, token);
        await loadRemoteList();
      } catch (error) {
        setModelsError((error as Error).message);
      }
    } else {
      refreshGuest(renameGuest(guestRef.current, id, clean));
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    const id = deleteTarget.id;
    if (remoteHistory && token) {
      try {
        await api.deleteConversation(id, token);
        await loadRemoteList();
      } catch (error) {
        setModelsError((error as Error).message);
      }
    } else {
      refreshGuest(removeConversation(guestRef.current, id));
    }
    if (activeId === id) newChat();
    setDeleteTarget(null);
  };

  const exportConversation = (format: 'md' | 'json') => {
    setExportOpen(false);
    if (chat.messages.length === 0) return;
    const slug = currentTitle.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'conversation';
    if (format === 'json') {
      download(
        `${slug}.json`,
        JSON.stringify(
          {
            title: currentTitle,
            model,
            exported_at: new Date().toISOString(),
            messages: chat.messages.map(({ role, content, model: messageModel, createdAt }) => ({
              role,
              content,
              model: messageModel,
              created_at: new Date(createdAt).toISOString(),
            })),
          },
          null,
          2,
        ),
        'application/json',
      );
      return;
    }
    const body = chat.messages
      .map(
        (message) =>
          `## ${message.role === 'user' ? 'You' : 'Emberline'}\n\n${message.content || '_(empty)_'}\n${
            message.images?.length ? `\n_(${message.images.length} image attachment${message.images.length > 1 ? 's' : ''})_\n` : ''
          }`,
      )
      .join('\n---\n\n');
    download(
      `${slug}.md`,
      `# ${currentTitle}\n\n_Exported from Emberline on ${new Date().toLocaleString()}._\n\n---\n\n${body}\n`,
      'text/markdown',
    );
  };

  const submitAuth = async (event: React.FormEvent) => {
    event.preventDefault();
    setAuthBusy(true);
    setAuthMessage(null);
    try {
      const result = authMode === 'signin' ? await signIn(authEmail, authPassword) : await signUp(authEmail, authPassword);
      if (result.error) setAuthMessage(result.error);
      else if (result.message) setAuthMessage(result.message);
      else {
        setAuthOpen(false);
        setAuthPassword('');
        setAuthMessage(null);
      }
    } finally {
      setAuthBusy(false);
    }
  };

  const providerNote = modelsError
    ? modelsError
    : models.length === 0
      ? 'No model is available. Configure a provider on the backend.'
      : null;

  const activeModel = modelOptions.find((item) => item.id === model);
  const lastAssistantId = [...chat.messages].reverse().find((message) => message.role === 'assistant')?.id;
  const localTaskUnsuitable = Boolean(
    localMode &&
      [
        'reasoning',
        'mathematics',
        'coding',
        'summarisation',
        'research',
        'document-qa',
        'document-summary',
        'data-analysis',
        'long-form-writing',
      ].includes(orchestrationTask),
  );

  return (
    <div className="app-shell">
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        conversations={conversations}
        activeId={activeId}
        search={search}
        onSearch={setSearch}
        onNew={newChat}
        onSelect={(id) => void selectConversation(id)}
        onRename={rename}
        onDelete={(conversation) => setDeleteTarget(conversation)}
        onSignIn={() => {
          setAuthOpen(true);
          setSidebarOpen(false);
        }}
        onSignOut={() => void signOut()}
        userEmail={user?.email ?? null}
        authEnabled={authEnabled}
      />

      <div className="app-main">
        <div className="chat-topbar">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              className="icon-btn mobile-only"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open conversation sidebar"
            >
              <Menu size={17} />
            </button>
            <span className="chat-title">{currentTitle}</span>
            {projectId && token ? (
              <Link
                href={`/projects/${projectId}`}
                className="hidden rounded-full border border-[var(--hairline)] px-2 py-0.5 text-[0.58rem] uppercase tracking-[0.12em] text-[var(--apricot)] sm:inline"
                title="Project context is active for this conversation"
              >
                Project · {projectName || 'loading'}
              </Link>
            ) : null}
            {token && remoteHistory ? (
              <label className="chat-scope" title="Retrieval scope is enforced by the backend">
                <span>Scope</span>
                <select
                  aria-label="Knowledge context scope"
                  value={contextScope === 'collection' ? `collection:${collectionId || ''}` : contextScope}
                  onChange={(event) => {
                    const value = event.target.value;
                    if (value.startsWith('collection:')) {
                      setContextScope('collection');
                      setCollectionId(value.slice('collection:'.length) || null);
                    } else {
                      setContextScope(value as ContextScope);
                      setCollectionId(null);
                    }
                    setDocuments([]);
                  }}
                >
                  {projectId ? <option value="project">Project knowledge</option> : null}
                  <option value="global">Global chat</option>
                  {(projectId ? projectCollections : ownedCollections).map((item) => (
                    <option key={item.id} value={`collection:${item.id}`}>
                      Collection · {item.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            {token && remoteHistory && contextScope !== 'global' ? (
              <span
                className="hidden rounded-full border border-[var(--hairline-soft)] px-2 py-0.5 text-[0.58rem] text-[var(--faint)] lg:inline"
                title="The backend verifies project and collection ownership before retrieval"
              >
                {projectId
                  ? `${projectCollections.length} attached collection(s)`
                  : contextScope === 'collection'
                    ? 'Collection scope'
                    : 'No project scope'}
                {localMode ? ' · local model cannot retrieve documents' : ''}
              </span>
            ) : null}
            {loadingConversation ? <span className="spinner" aria-label="Loading conversation" /> : null}
            {!remoteHistory ? (
              <span className="hidden rounded-full border border-[var(--hairline-soft)] px-2 py-0.5 text-[0.58rem] uppercase tracking-[0.12em] text-[var(--faint)] sm:inline">
                Guest · local
              </span>
            ) : null}
            {localMode ? (
              <span className="hidden rounded-full border border-[var(--hairline-soft)] px-2 py-0.5 text-[0.58rem] uppercase tracking-[0.12em] text-[var(--faint)] sm:inline">
                Local · {deviceLabel(chat.local.device)}
              </span>
            ) : null}
          </div>
          <div className="flex items-center gap-1">
            <button type="button" className="icon-btn" onClick={() => setDocumentOpen((open) => !open)} aria-label="Toggle document reader" title="Document reader">
              <FileText size={15} />
            </button>
            <div className="relative">
              <button
                type="button"
                className="icon-btn"
                onClick={() => setExportOpen((open) => !open)}
                aria-label="Export conversation"
                title="Export conversation"
                aria-expanded={exportOpen}
              >
                <Download size={15} />
              </button>
              {exportOpen ? (
                <div className="absolute right-0 top-9 z-30 w-40 rounded-lg border border-[var(--hairline)] bg-[var(--surface-strong)] p-1 shadow-xl">
                  <button type="button" className="side-link !py-1.5 !text-xs" onClick={() => exportConversation('md')}>
                    Export as Markdown
                  </button>
                  <button type="button" className="side-link !py-1.5 !text-xs" onClick={() => exportConversation('json')}>
                    Export as JSON
                  </button>
                </div>
              ) : null}
            </div>
            <Link href="/images" className="icon-btn" aria-label="Open Image Studio" title="Image Studio">
              <ImageIcon size={15} />
            </Link>
            <button type="button" className="icon-btn" onClick={newChat} aria-label="New chat" title="New chat">
              <Plus size={16} />
            </button>
          </div>
        </div>

        {providerNote ? (
          <div className="border-b border-[var(--hairline-soft)] px-4 py-2 text-center text-[0.7rem] text-[#f0b4a6]">
            {providerNote}
          </div>
        ) : null}
        {chat.error ? (
          <div className="border-b border-[rgba(232,128,106,0.25)] bg-[rgba(232,128,106,0.06)] px-4 py-2 text-center text-[0.7rem] text-[#f0b4a6]" role="alert">
            {chat.error}
          </div>
        ) : null}
        {chat.warning ? (
          <div className="border-b border-[var(--hairline-soft)] px-4 py-2 text-center text-[0.7rem] text-[var(--muted)]">
            {chat.warning}
          </div>
        ) : null}
        {autoNotice ? (
          <div
            className="border-b border-[var(--hairline-soft)] px-4 py-2 text-center text-[0.7rem] text-[var(--muted)]"
            role="status"
          >
            {autoNotice}
          </div>
        ) : null}
        {localNotice ? (
          <div
            className="border-b border-[var(--hairline-soft)] px-4 py-2 text-center text-[0.7rem] text-[var(--muted)]"
            role="status"
          >
            {localNotice}
          </div>
        ) : null}
        {localTaskUnsuitable ? (
          <div
            className="border-b border-[var(--hairline-soft)] px-4 py-2 text-center text-[0.7rem] text-[var(--muted)]"
            role="status"
          >
            dk_delta is a lightweight local model with about 4K context and 256 output tokens.
            It is not recommended for this task. Hosted models such as dk_beta or dk_alpha may
            suit it better. Your manual model selection is kept and nothing is switched
            automatically.
          </div>
        ) : null}

        <div className="chat-scroll" ref={scrollRef} onScroll={handleScroll} style={{ position: 'relative' }}>
          <div className="chat-body">
            {chat.messages.length === 0 ? (
              <EmptyState
                onPrompt={(prompt) => setPromptSeed(prompt)}
                onOpenDocuments={() => setDocumentOpen(true)}
                modelLabel={activeModel?.label || 'No model'}
                providerNote={null}
              />
            ) : (
              <div>
                {chat.messages.map((message) => (
                  <ChatMessage
                    key={message.id}
                    message={message}
                    isStreaming={chat.streaming && message.id === lastAssistantId}
                    canRegenerate={message.id === lastAssistantId && !!model}
                    canSpeak={Boolean(speechModel)}
                    isSpeaking={speakingId === message.id}
                    onSpeak={() => void speak(message.content, message.id)}
                    onEdit={chat.editAndResend}
                    onRegenerate={chat.regenerate}
                  />
                ))}
              </div>
            )}
          </div>
          {showJumpToLatest && chat.messages.length > 0 ? (
            <button
              type="button"
              className="scroll-to-latest"
              onClick={scrollToLatest}
              aria-label="Scroll to latest message"
            >
              ↓ Latest
            </button>
          ) : null}
        </div>

        {documentOpen && config ? (
          <DocumentPanel
            open={documentOpen}
            onClose={() => setDocumentOpen(false)}
            onSend={(text, documentIds) => {
              chat.send(text, undefined, documentIds);
              setDocumentOpen(false);
            }}
            onAttachDocument={attachDocument}
            persistenceEnabled={Boolean(config.persistence_enabled)}
            ocrEnabled={config.ocr_enabled}
            maxMb={config.max_upload_mb}
            maxPages={config.max_pdf_pages}
            token={token}
          />
        ) : null}

        <div className="composer-wrap">
          <div className="composer-inner">
            <ModelIntelligencePanel
              models={modelOptions}
              recommendation={recommendation}
              task={orchestrationTask}
              onTaskChange={(task) => {
                setOrchestrationTouched(true);
                orchestrationTaskRef.current = task;
                setOrchestrationTask(task);
              }}
              currentModelId={model}
              onSelectModel={changeModelManually}
              executionPreference={
                settings.orchestrationExecutionPreference as ExecutionPreference
              }
              costPreference={settings.orchestrationCostPreference as CostPreference}
              automaticSelection={
                settings.orchestrationAutomaticSelection &&
                !settings.orchestrationRecommendationOnly
              }
              manualOverride={settings.orchestrationManualOverride}
              streaming={chat.streaming}
              userManuallyChose={userManuallyChoseModel}
              onApplyRecommendation={changeModelManually}
            />
          </div>
          <Composer
            onSend={handleSend}
            onStop={chat.stop}
            documents={documents}
            onRemoveDocument={(id) =>
              setDocuments((current) => current.filter((item) => item.id !== id))
            }
            streaming={chat.streaming}
            models={modelOptions}
            model={model}
            onModelChange={changeModelManually}
            onOpenDocuments={() => setDocumentOpen(true)}
            disabled={!model}
            localMode={localMode}
            localState={chat.local}
            draft={promptSeed}
            onDraftUsed={() => setPromptSeed(null)}
            responseMode={settings.responseMode}
            responseLength={settings.responseLength}
            onResponseModeChange={(mode) => update({ responseMode: mode })}
            onResponseLengthChange={(length) => update({ responseLength: length })}
            webSearch={{
              available: Boolean(config?.web_search?.available),
              configured: Boolean(config?.web_search?.configured),
              enabled: settings.webSearchEnabled,
              mode: settings.webSearchMode,
              freshness: settings.webSearchFreshness,
              depth: settings.webSearchDepth,
              startDate: settings.webSearchStartDate,
              endDate: settings.webSearchEndDate,
              onToggle: (enabled) =>
                update({
                  webSearchEnabled: enabled,
                  ...(enabled && settings.webSearchMode === 'off'
                    ? { webSearchMode: 'manual' as const }
                    : {}),
                }),
              onModeChange: (mode) =>
                update({
                  webSearchMode: mode,
                  ...(mode === 'off' ? { webSearchEnabled: false } : {}),
                }),
              onFreshnessChange: (freshness) => update({ webSearchFreshness: freshness }),
              onDepthChange: (depth) => update({ webSearchDepth: depth }),
              onStartDateChange: (value) => update({ webSearchStartDate: value }),
              onEndDateChange: (value) => update({ webSearchEndDate: value }),
            }}
            history={chat.messages}
            voice={{
              enabled: Boolean(transcriptionModel),
              modelLabel: transcriptionModel?.label ?? null,
              maxSeconds: transcriptionModel?.max_duration_seconds ?? 600,
              maxMb: transcriptionModel?.max_upload_mb ?? 25,
              autoSend: settings.audioAutoSendTranscript,
              onTranscribe: handleTranscribeForChat,
            }}
          />
          {speechNotice ? (
            <p className="audio-error audio-chat-notice" role="alert">
              {speechNotice}
            </p>
          ) : null}
        </div>
      </div>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete conversation?"
        message={`"${deleteTarget?.title ?? ''}" and its messages will be removed. This cannot be undone.`}
        confirmLabel="Delete"
        onConfirm={() => void confirmDelete()}
        onClose={() => setDeleteTarget(null)}
        danger
      />

      <Dialog open={authOpen} title={authMode === 'signin' ? 'Sign in to sync' : 'Create an account'} onClose={() => setAuthOpen(false)}>
        <p className="mt-1 text-xs leading-relaxed text-[var(--muted)]">
          Accounts keep conversations and generated images in Supabase, separate from other users.
        </p>
        <form onSubmit={(event) => void submitAuth(event)}>
          <div className="field">
            <label htmlFor="auth-email">Email</label>
            <input
              id="auth-email"
              type="email"
              className="input"
              value={authEmail}
              onChange={(event) => setAuthEmail(event.target.value)}
              autoComplete="email"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              type="password"
              className="input"
              value={authPassword}
              onChange={(event) => setAuthPassword(event.target.value)}
              autoComplete={authMode === 'signin' ? 'current-password' : 'new-password'}
              minLength={6}
              required
            />
          </div>
          {authMessage ? <p className="mt-3 text-xs text-[#f0b4a6]">{authMessage}</p> : null}
          <button type="submit" className="btn-primary mt-4 w-full" disabled={authBusy}>
            {authBusy ? 'Working…' : authMode === 'signin' ? 'Sign in' : 'Create account'}
          </button>
        </form>
        <button
          type="button"
          className="mt-3 w-full text-center text-[0.72rem] text-[var(--muted)] underline"
          onClick={() => {
            setAuthMode(authMode === 'signin' ? 'signup' : 'signin');
            setAuthMessage(null);
          }}
        >
          {authMode === 'signin' ? 'Need an account? Sign up' : 'Already have an account? Sign in'}
        </button>
      </Dialog>

    </div>
  );
}
