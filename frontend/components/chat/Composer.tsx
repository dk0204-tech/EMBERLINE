'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowUp, ChevronDown, FileText, Globe, ImagePlus, Mic, Paperclip, Square, X } from 'lucide-react';
import GlassSurface from '@/components/ai/GlassSurface';
import { AudioRecorder } from '@/components/audio/AudioRecorder';
import { MAX_CHAT_IMAGES, prepareImage } from '@/lib/image';
import { formatContext, modelOptionLabel, modelSummary } from '@/lib/models';
import { displayModelName } from '@/lib/model-identity';
import {
  LENGTH_LABELS,
  MODE_LABELS,
  estimateContextUsage,
  estimateTextTokens,
  generationControlsFor,
} from '@/lib/context-budget';
import {
  LOCAL_MODEL_ATTACHMENT_NOTICE,
  LOCAL_MODEL_LIMITS,
  LOCAL_MODEL_LIMITS_NOTICE,
  describeLocalState,
} from '@/lib/local-inference/model-config';
import type { LocalState } from '@/lib/local-inference/types';
import {
  WEB_SEARCH_DEPTH_LABELS,
  WEB_SEARCH_FRESHNESS_LABELS,
  WEB_SEARCH_MODE_LABELS,
  webSearchControlStatus,
} from '@/lib/web-search';
import type {
  ChatMessage,
  DocumentSummary,
  ImageAttachment,
  ModelInfo,
  ResponseLength,
  ResponseMode,
  WebSearchDepth,
  WebSearchFreshness,
  WebSearchMode,
} from '@/lib/types';

const MAX_CHARS = 8000;

export function Composer({
  onSend,
  onStop,
  streaming,
  models,
  model,
  onModelChange,
  onOpenDocuments,
  disabled,
  draft,
  onDraftUsed,
  documents,
  onRemoveDocument,
  localMode,
  localState,
  voice,
  responseMode,
  responseLength,
  onResponseModeChange,
  onResponseLengthChange,
  webSearch,
  history,
}: {
  onSend: (text: string, images?: ImageAttachment[]) => void;
  onStop: () => void;
  streaming: boolean;
  models: ModelInfo[];
  model: string | null;
  onModelChange: (id: string) => void;
  onOpenDocuments: () => void;
  disabled?: boolean;
  draft?: string | null;
  onDraftUsed?: () => void;
  documents: DocumentSummary[];
  onRemoveDocument: (id: string) => void;
  localMode?: boolean;
  localState?: LocalState | null;
  responseMode: ResponseMode;
  responseLength: ResponseLength;
  onResponseModeChange: (mode: ResponseMode) => void;
  onResponseLengthChange: (length: ResponseLength) => void;
  webSearch?: {
    available: boolean;
    configured: boolean;
    enabled: boolean;
    mode: WebSearchMode;
    freshness: WebSearchFreshness;
    depth: WebSearchDepth;
    startDate?: string;
    endDate?: string;
    onToggle: (enabled: boolean) => void;
    onModeChange: (mode: WebSearchMode) => void;
    onFreshnessChange: (freshness: WebSearchFreshness) => void;
    onDepthChange: (depth: WebSearchDepth) => void;
    onStartDateChange?: (value: string) => void;
    onEndDateChange?: (value: string) => void;
  };
  history?: Pick<ChatMessage, 'role' | 'content' | 'images'>[];
  voice?: {
    enabled: boolean;
    modelLabel: string | null;
    maxSeconds: number;
    maxMb: number;
    autoSend: boolean;
    onTranscribe: (file: Blob, filename: string) => Promise<string>;
  };
}) {
  const [value, setValue] = useState('');
  const [images, setImages] = useState<ImageAttachment[]>([]);
  const [imageError, setImageError] = useState<string | null>(null);
  const [visionNotice, setVisionNotice] = useState<string | null>(null);
  const [busyAttachment, setBusyAttachment] = useState(false);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const selectedModel = models.find((item) => item.id === model) ?? null;
  const visionModel = models.find((item) => item.vision) ?? null;
  const controls = generationControlsFor(selectedModel);
  const activeMode = controls.supportedModes.includes(responseMode)
    ? responseMode
    : controls.defaultMode;
  const activeLength = controls.supportedLengths.includes(responseLength)
    ? responseLength
    : controls.defaultLength;
  const contextUsage = estimateContextUsage({
    messages: history ?? [],
    draft: value,
    model: selectedModel,
    responseLength: activeLength,
  });
  const latestContent = [...(history ?? []), { content: value }]
    .reverse()
    .find((item) => (item.content ?? '').trim())?.content ?? '';
  const localCurrentTooLarge = Boolean(
    localMode && latestContent.trim().length > LOCAL_MODEL_LIMITS.maxContextCharacters,
  );
  const localTokenTooLarge = Boolean(
    localMode &&
      estimateTextTokens(latestContent.trim()) + LOCAL_MODEL_LIMITS.maxNewTokens + 512 >
        LOCAL_MODEL_LIMITS.contextWindow,
  );
  const localBudgetExceeded = Boolean(
    localMode &&
      !localCurrentTooLarge &&
      !localTokenTooLarge &&
      contextUsage.localCharacterCount > contextUsage.localCharacterLimit,
  );

  useEffect(() => {
    if (!draft) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sync the external draft prop into the editor after mount
    setValue(draft);
    onDraftUsed?.();
    textareaRef.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft]);

  const submit = () => {
    if (streaming || disabled) return;
    if (!value.trim() && images.length === 0) return;
    if (localMode && (localCurrentTooLarge || localTokenTooLarge)) return;
    if (localMode && images.length > 0) {
      setImageError(LOCAL_MODEL_ATTACHMENT_NOTICE);
      return;
    }
    // Manual model selection wins: never silently send an image to a
    // text-only model and never switch the selected model without approval.
    if (images.length > 0 && selectedModel && !selectedModel.vision) {
      setImageError(
        `${displayModelName(selectedModel.id)} cannot read images. Remove the image or use the explicit switch button.`,
      );
      return;
    }
    onSend(value.trim(), images.length ? images : undefined);
    setValue('');
    setImages([]);
    setImageError(null);
    setVisionNotice(null);
    if (textareaRef.current) textareaRef.current.style.height = 'auto';
  };

  const attach = async (file: File | undefined) => {
    if (!file) return;
    if (localMode) {
      setImageError(LOCAL_MODEL_ATTACHMENT_NOTICE);
      if (fileRef.current) fileRef.current.value = '';
      return;
    }
    if (images.length >= MAX_CHAT_IMAGES) {
      setImageError(`You can attach at most ${MAX_CHAT_IMAGES} images per message.`);
      if (fileRef.current) fileRef.current.value = '';
      return;
    }
    setBusyAttachment(true);
    setImageError(null);
    setVisionNotice(null);
    try {
      const prepared = await prepareImage(file);
      setImages((current) =>
        current.length >= MAX_CHAT_IMAGES
          ? current
          : [...current, { mime: prepared.mime, data: prepared.data }],
      );
      const active = models.find((item) => item.id === model);
      if (visionModel && !active?.vision) {
        // Show the incompatibility and an explicit switch action instead of
        // changing the user's selected model silently.
        setVisionNotice(
          `${active ? displayModelName(active.id) : 'The selected model'} cannot read images. Switch to ${visionModel.label} to send this image, or remove the image.`,
        );
      }
    } catch (error) {
      setImageError((error as Error).message);
    } finally {
      setBusyAttachment(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  return (
    <div className="composer-inner">
      <div className="composer-glass">
        <GlassSurface
          width="100%"
          height="auto"
          borderRadius={18}
          borderWidth={0.07}
          brightness={52}
          opacity={0.9}
          blur={14}
          displace={0.5}
          backgroundOpacity={0.1}
          saturation={1.2}
          distortionScale={-180}
          redOffset={0}
          greenOffset={8}
          blueOffset={18}
          mixBlendMode="normal"
          refraction
          renderer="auto"
        >
          <div className="composer-box w-full">
            {documents.length > 0 ? (
              <div className="attachment-row">
                {documents.map((document) => (
                  <div className="attachment-chip" key={document.id}>
                    <FileText size={12} />
                    <span className="max-w-[160px] truncate">{document.filename}</span>
                    <span className="opacity-60">{document.page_count}p</span>
                    <button
                      type="button"
                      className="icon-btn !h-5 !w-5"
                      onClick={() => onRemoveDocument(document.id)}
                      aria-label={`Remove ${document.filename} from this conversation`}
                    >
                      <X size={11} />
                    </button>
                  </div>
                ))}
              </div>
            ) : null}

            {images.length > 0 ? (
              <div className="attachment-row">
                {images.map((image, index) => (
                  <div className="attachment-chip" key={`${image.mime}-${index}`}>
                    <img src={`data:${image.mime};base64,${image.data}`} alt="" />
                    <span>Image {index + 1}</span>
                    <button
                      type="button"
                      className="icon-btn !h-5 !w-5"
                      onClick={() => {
                        const next = images.filter((_, i) => i !== index);
                        setImages(next);
                        if (next.length === 0) setVisionNotice(null);
                      }}
                      aria-label={`Remove image ${index + 1}`}
                    >
                      <X size={11} />
                    </button>
                  </div>
                ))}
              </div>
            ) : null}

            {visionNotice && images.length > 0 ? (
              <div className="attachment-row" role="status">
                <span className="text-[0.68rem] text-[var(--muted)]">{visionNotice}</span>
                {visionModel ? (
                  <button
                    type="button"
                    className="btn-ghost !px-2 !py-1 !text-[0.65rem]"
                    onClick={() => {
                      onModelChange(visionModel.id);
                      setVisionNotice(null);
                      setImageError(null);
                    }}
                  >
                    Switch to {visionModel.label}
                  </button>
                ) : null}
              </div>
            ) : null}

            <label htmlFor="composer-input" className="sr-only">
              Message Emberline
            </label>
            <textarea
              id="composer-input"
              ref={textareaRef}
              className="composer-input"
              rows={1}
              value={value}
              placeholder="Ask anything, or attach an image…"
              maxLength={MAX_CHARS}
              onChange={(event) => {
                setValue(event.target.value);
                event.target.style.height = 'auto';
                event.target.style.height = `${Math.min(event.target.scrollHeight, 180)}px`;
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  submit();
                }
              }}
            />

            <div className="flex flex-wrap items-center gap-2 px-3 pb-1 text-[0.65rem] text-[var(--muted)]">
              {selectedModel && !localMode && controls.supportedModes.length > 1 ? (
                <label className="inline-flex items-center gap-1">
                  <span>Mode</span>
                  <select
                    className="model-select !py-0.5 !text-[0.65rem]"
                    value={activeMode}
                    onChange={(event) => onResponseModeChange(event.target.value as ResponseMode)}
                    aria-label="Response mode"
                    disabled={streaming}
                  >
                    {controls.supportedModes.map((mode) => (
                      <option key={mode} value={mode}>
                        {MODE_LABELS[mode]}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {selectedModel && !localMode && controls.supportedLengths.length > 1 ? (
                <label className="inline-flex items-center gap-1">
                  <span>Length</span>
                  <select
                    className="model-select !py-0.5 !text-[0.65rem]"
                    value={activeLength}
                    onChange={(event) =>
                      onResponseLengthChange(event.target.value as ResponseLength)
                    }
                    aria-label="Response length"
                    disabled={streaming}
                  >
                    {controls.supportedLengths.map((length) => (
                      <option key={length} value={length}>
                        {LENGTH_LABELS[length]}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {localMode ? (
                <span className="font-medium">Lightweight local model · fixed limits</span>
              ) : null}
            </div>

            {webSearch ? (
              <div className="px-3 pb-1" aria-label="Web search controls">
                <div className="flex flex-wrap items-center gap-2 text-[0.65rem] text-[var(--muted)]">
                  {(() => {
                    const active =
                      webSearch.mode === 'automatic' ||
                      (webSearch.mode === 'manual' && webSearch.enabled);
                    const unavailable = !webSearch.available || !webSearch.configured;
                    return (
                      <button
                        type="button"
                        className="btn-ghost inline-flex items-center gap-1 !px-2 !py-0.5 !text-[0.65rem]"
                        data-active={active}
                        aria-pressed={active}
                        aria-label="Search the web"
                        title={
                          unavailable
                            ? webSearchControlStatus(webSearch)
                            : active
                              ? 'Web search is on. Click to turn it off.'
                              : 'Search the web for this request'
                        }
                        disabled={streaming || unavailable}
                        onClick={() => {
                          if (active) {
                            webSearch.onToggle(false);
                            webSearch.onModeChange('off');
                          } else {
                            webSearch.onToggle(true);
                            webSearch.onModeChange('manual');
                          }
                        }}
                      >
                        <Globe size={12} />
                        Search Web
                        {active ? <span aria-hidden="true">· On</span> : null}
                      </button>
                    );
                  })()}
                  <label className="inline-flex items-center gap-1">
                    <span>Web</span>
                    <select
                      className="model-select !py-0.5 !text-[0.65rem]"
                      value={webSearch.mode}
                      onChange={(event) =>
                        webSearch.onModeChange(event.target.value as WebSearchMode)
                      }
                      aria-label="Web search mode"
                      disabled={streaming || !webSearch.available || !webSearch.configured}
                    >
                      {(Object.keys(WEB_SEARCH_MODE_LABELS) as WebSearchMode[]).map((mode) => (
                        <option key={mode} value={mode}>
                          {WEB_SEARCH_MODE_LABELS[mode]}
                        </option>
                      ))}
                    </select>
                  </label>
                  {webSearch.mode !== 'off' ? (
                    <>
                      <label className="inline-flex items-center gap-1">
                        <span>Freshness</span>
                        <select
                          className="model-select !py-0.5 !text-[0.65rem]"
                          value={webSearch.freshness}
                          onChange={(event) =>
                            webSearch.onFreshnessChange(event.target.value as WebSearchFreshness)
                          }
                          aria-label="Web freshness"
                          disabled={streaming || !webSearch.available || !webSearch.configured}
                        >
                          {(Object.keys(WEB_SEARCH_FRESHNESS_LABELS) as WebSearchFreshness[]).map(
                            (freshness) => (
                              <option key={freshness} value={freshness}>
                                {WEB_SEARCH_FRESHNESS_LABELS[freshness]}
                              </option>
                            ),
                          )}
                        </select>
                      </label>
                      <label className="inline-flex items-center gap-1">
                        <span>Depth</span>
                        <select
                          className="model-select !py-0.5 !text-[0.65rem]"
                          value={webSearch.depth}
                          onChange={(event) =>
                            webSearch.onDepthChange(event.target.value as WebSearchDepth)
                          }
                          aria-label="Web search depth"
                          disabled={streaming || !webSearch.available || !webSearch.configured}
                        >
                          {(Object.keys(WEB_SEARCH_DEPTH_LABELS) as WebSearchDepth[]).map((depth) => (
                            <option key={depth} value={depth}>
                              {WEB_SEARCH_DEPTH_LABELS[depth]}
                            </option>
                          ))}
                        </select>
                      </label>
                    </>
                  ) : null}
                  {webSearch.mode !== 'off' && webSearch.freshness === 'custom' ? (
                    <span className="inline-flex flex-wrap items-center gap-1">
                      <label className="inline-flex items-center gap-1">
                        <span>From</span>
                        <input
                          type="date"
                          className="input !w-auto !px-1.5 !py-0.5 !text-[0.65rem]"
                          value={webSearch.startDate ?? ''}
                          max={webSearch.endDate || undefined}
                          onChange={(event) => webSearch.onStartDateChange?.(event.target.value)}
                          aria-label="Web search start date"
                          disabled={streaming || !webSearch.available || !webSearch.configured}
                        />
                      </label>
                      <label className="inline-flex items-center gap-1">
                        <span>To</span>
                        <input
                          type="date"
                          className="input !w-auto !px-1.5 !py-0.5 !text-[0.65rem]"
                          value={webSearch.endDate ?? ''}
                          min={webSearch.startDate || undefined}
                          onChange={(event) => webSearch.onEndDateChange?.(event.target.value)}
                          aria-label="Web search end date"
                          disabled={streaming || !webSearch.available || !webSearch.configured}
                        />
                      </label>
                    </span>
                  ) : null}
                </div>
                <p className="mt-1 text-[0.62rem] leading-relaxed text-[var(--faint)]" role="status">
                  {webSearchControlStatus(webSearch)}
                </p>
              </div>
            ) : null}

            <div className="composer-tools">
              <input
                ref={fileRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                className="sr-only"
                aria-label="Upload an image"
                onChange={(event) => void attach(event.target.files?.[0])}
                id="composer-image"
              />
              <button
                type="button"
                className="icon-btn"
                onClick={() => fileRef.current?.click()}
                aria-label="Attach an image"
                title="Attach an image"
                disabled={busyAttachment}
              >
                <ImagePlus size={15} />
              </button>
              <button
                type="button"
                className="icon-btn"
                onClick={onOpenDocuments}
                aria-label="Read a document"
                title={localMode ? 'The local model is text-only' : 'Read a document with OCR'}
                disabled={localMode}
              >
                <FileText size={15} />
              </button>
              {voice ? (
                <button
                  type="button"
                  className="icon-btn"
                  data-active={voiceOpen}
                  onClick={() => setVoiceOpen((current) => !current)}
                  aria-label="Record a voice message"
                  aria-expanded={voiceOpen}
                  title={
                    voice.enabled
                      ? `Transcribe with ${voice.modelLabel ?? 'a hosted audio model'}`
                      : 'No hosted transcription model is configured'
                  }
                  disabled={!voice.enabled || streaming}
                >
                  <Mic size={15} />
                </button>
              ) : null}
              <button
                type="button"
                className="icon-btn"
                onClick={() => {
                  /* attachment panel keeps the same file input */
                  fileRef.current?.click();
                }}
                aria-label="Attach a file"
                title="Attach a file"
              >
                <Paperclip size={15} />
              </button>

              <span className="spacer" />

              <div className="model-picker">
                <div className="select-wrap">
                  <label htmlFor="model-select" className="sr-only">
                    Model
                  </label>
                  <select
                    id="model-select"
                    className="model-select"
                    value={model ?? ''}
                    onChange={(event) => onModelChange(event.target.value)}
                    disabled={models.length === 0}
                  >
                    {!model ? (
                      <option value="" disabled>
                        Choose a model
                      </option>
                    ) : null}
                    {models.map((item) => (
                      <option key={item.id} value={item.id}>
                        {modelOptionLabel(item)}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={12} />
                </div>
                {selectedModel ? (
                  <span
                    className="model-meta"
                    aria-live="polite"
                    title={
                      selectedModel.underlying_model || selectedModel.remote_id
                        ? `Provider ${selectedModel.provider} · model ${selectedModel.underlying_model || selectedModel.remote_id}`
                        : undefined
                    }
                  >
                    {modelSummary(selectedModel)}
                  </span>
                ) : null}
              </div>

              {streaming ? (
                <button type="button" className="send-btn stop" onClick={onStop} aria-label="Stop generating">
                  <Square size={11} fill="currentColor" />
                  Stop
                </button>
              ) : (
                <button
                  type="button"
                  className="send-btn"
                  onClick={submit}
                  disabled={
                    disabled ||
                    localCurrentTooLarge ||
                    localTokenTooLarge ||
                    (!value.trim() && images.length === 0)
                  }
                  aria-label="Send message"
                >
                  <ArrowUp size={16} />
                </button>
              )}
            </div>
          </div>
        </GlassSurface>
      </div>
      {voice && voiceOpen ? (
        <div className="composer-voice">
          <div className="composer-voice-head">
            <span>
              <Mic size={13} />
              Voice message
            </span>
            <span>{voice.modelLabel ? `Transcribes with ${voice.modelLabel}` : 'No model available'}</span>
          </div>
          <AudioRecorder
            busy={streaming}
            maxSeconds={voice.maxSeconds}
            maxMb={voice.maxMb}
            disabled={!voice.enabled}
            onTranscribe={async (file, filename) => {
              const transcript = await voice.onTranscribe(file, filename);
              const text = transcript.trim();
              if (!text) throw new Error('No speech was detected. Try another recording.');
              setValue(text);
              textareaRef.current?.focus();
              if (voice.autoSend && !streaming && !disabled) {
                onSend(text, images.length ? images : undefined);
                setValue('');
                setImages([]);
              }
              return true;
            }}
          />
          <p className="composer-hint">
            Audio is sent to the selected hosted transcription provider. The transcript is inserted
            here for review and is never sent to a text-only model as audio.
          </p>
        </div>
      ) : null}
      {selectedModel ? (
        <div className="mt-2 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 text-center text-[0.63rem] leading-relaxed text-[var(--faint)]">
          <span>
            Context estimate: ~{contextUsage.estimatedInputTokens.toLocaleString()} input /{' '}
            {contextUsage.contextWindow.toLocaleString()} tokens · available response budget{' '}
            {contextUsage.responseBudgetTokens.toLocaleString()} tokens · room left ~
            {contextUsage.inputRoomTokens.toLocaleString()}
          </span>
          <span>
            {displayModelName(selectedModel.id)} · {selectedModel.provider} ·{' '}
            {selectedModel.underlying_model || selectedModel.remote_id || selectedModel.provider} ·{' '}
            {formatContext(selectedModel.context_window) ?? 'context unknown'} · max output{' '}
            {selectedModel.max_output_tokens.toLocaleString()}
          </span>
        </div>
      ) : null}
      {localMode ? (
        <p className="composer-hint mx-auto mt-1 max-w-3xl text-center" role="note">
          {LOCAL_MODEL_LIMITS_NOTICE}
        </p>
      ) : null}
      {localCurrentTooLarge || localTokenTooLarge ? (
        <p className="composer-hint mx-auto mt-1 max-w-3xl text-center !text-[#f0b4a6]" role="alert">
          This input is too large for dk_delta. The lightweight local model supports up to{' '}
          {LOCAL_MODEL_LIMITS.maxContextCharacters.toLocaleString()} input characters, about{' '}
          {Math.round(LOCAL_MODEL_LIMITS.contextWindow / 1024)}K context and{' '}
          {LOCAL_MODEL_LIMITS.maxNewTokens} output tokens. It was not truncated and is not sent.
          Shorten it or select a hosted model such as dk_beta. Large material can be used in the
          Document workspace with a hosted model.
        </p>
      ) : localBudgetExceeded ? (
        <p className="composer-hint mx-auto mt-1 max-w-3xl text-center !text-[#f0b4a6]" role="alert">
          The conversation exceeds dk_delta&apos;s {LOCAL_MODEL_LIMITS.maxContextCharacters.toLocaleString()}-character
          input budget. Earlier complete messages may be omitted with a warning. The current message
          is not truncated.
        </p>
      ) : null}
      <div className="flex items-center justify-center gap-3">
        <p className="composer-hint">
          Enter to send · Shift + Enter for a new line · {value.length}/{MAX_CHARS}
        </p>
        {localMode && localState ? (
          <p className="composer-hint local-hint" aria-live="polite">
            <span className="dot" aria-hidden="true" />
            {describeLocalState(localState)}
          </p>
        ) : null}
        {imageError ? <p className="composer-hint !text-[#f0b4a6]">{imageError}</p> : null}
      </div>
    </div>
  );
}
