'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { Check, Clipboard, Download, MessageSquarePlus, Trash2 } from 'lucide-react';
import { AudioRecorder } from './AudioRecorder';
import { api } from '@/lib/api';
import {
  audioModelOptionLabel,
  formatBytes,
  formatDuration,
  type AudioModelInfo,
  type TranscriptionResponse,
  type TranscriptionSummary,
} from '@/lib/audio';
import { useSettings } from '@/hooks/useSettings';

export function TranscriptionWorkspace({
  token,
  models,
  maxMb,
  maxSeconds,
  onUseInChat,
}: {
  token: string | null;
  models: AudioModelInfo[];
  maxMb: number;
  maxSeconds: number;
  onUseInChat: (text: string) => void;
}) {
  const { settings } = useSettings();
  const available = useMemo(() => models.filter((model) => model.available), [models]);
  const [modelChoice, setModelChoice] = useState('');
  const [language, setLanguage] = useState('');
  const [prompt, setPrompt] = useState('');
  const [persist, setPersist] = useState(settings.audioRetainTranscripts);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TranscriptionResponse | null>(null);
  const [draft, setDraft] = useState('');
  const [copied, setCopied] = useState(false);
  const [history, setHistory] = useState<TranscriptionSummary[]>([]);
  const [historyEnabled, setHistoryEnabled] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const defaultModel = available.some(
    (item) => item.id === settings.audioDefaultTranscriptionModel,
  )
    ? settings.audioDefaultTranscriptionModel
    : available[0]?.id ?? '';
  const model = available.some((item) => item.id === modelChoice) ? modelChoice : defaultModel;

  const loadHistory = useCallback(async () => {
    if (!token) {
      setHistory([]);
      setHistoryEnabled(false);
      return;
    }
    try {
      const data = await api.transcriptions(token, 20);
      setHistory(data.items);
      setHistoryEnabled(data.persistence_enabled);
      setHistoryError(null);
    } catch (cause) {
      setHistoryError((cause as Error).message);
    }
  }, [token]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- history is fetched after the session is known
    void loadHistory();
  }, [loadHistory]);

  const transcribe = async (file: Blob, filename: string): Promise<boolean> => {
    if (!model) {
      setError('No hosted transcription model is configured on this server.');
      return false;
    }
    setBusy(true);
    setError(null);
    try {
      const data = await api.transcribeAudio(
        file,
        {
          filename,
          model,
          language: language.trim() || null,
          prompt: prompt.trim() || null,
          persist: Boolean(persist && token),
        },
        token,
      );
      setResult(data);
      setDraft(data.text);
      if (data.persisted) void loadHistory();
      return true;
    } catch (cause) {
      setError((cause as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(draft);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard can be blocked */
    }
  };

  const download = () => {
    const blob = new Blob([draft], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'emberline-transcript.txt';
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const remove = async (id: string) => {
    if (!token) return;
    try {
      await api.deleteTranscription(id, token);
      setHistory((current) => current.filter((item) => item.id !== id));
    } catch (cause) {
      setHistoryError((cause as Error).message);
    }
  };

  return (
    <div className="audio-columns">
      <section className="audio-panel" aria-labelledby="transcribe-title">
        <div className="audio-panel-head">
          <div>
            <h2 id="transcribe-title">Transcribe a recording</h2>
            <p>Record or upload audio. Review the transcript before it goes to a chat model.</p>
          </div>
          <span className="audio-privacy">Audio is not retained</span>
        </div>

        {available.length === 0 ? (
          <div className="notice" role="status">
            No hosted transcription model is configured. Add a Groq, xAI, Gemini or Hugging Face
            server key to enable transcription. Audio models are never routed through a text chat
            model.
          </div>
        ) : null}

        <div className="audio-fields">
          <div className="field !mt-0">
            <label htmlFor="transcription-model">Model</label>
            <select
              id="transcription-model"
              className="input"
              value={model}
              onChange={(event) => setModelChoice(event.target.value)}
              disabled={busy || available.length === 0}
            >
              {models.map((item) => (
                <option key={item.id} value={item.id} disabled={!item.available}>
                  {audioModelOptionLabel(item)}
                </option>
              ))}
            </select>
          </div>
          <div className="field !mt-0">
            <label htmlFor="transcription-language">Language hint (optional)</label>
            <input
              id="transcription-language"
              className="input"
              placeholder="en, fr, ja…"
              maxLength={16}
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
              disabled={busy}
            />
          </div>
          <div className="field !mt-0 audio-field-wide">
            <label htmlFor="transcription-prompt">Vocabulary hint (optional)</label>
            <input
              id="transcription-prompt"
              className="input"
              placeholder="Names, acronyms or product terms"
              maxLength={1000}
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              disabled={busy}
            />
          </div>
        </div>

        <AudioRecorder
          onTranscribe={transcribe}
          busy={busy}
          maxSeconds={maxSeconds}
          maxMb={maxMb}
          disabled={available.length === 0}
        />

        {error ? (
          <p className="audio-error" role="alert">
            {error}
          </p>
        ) : null}

        {result ? (
          <div className="audio-result">
            <div className="audio-result-meta">
              <span>{result.provider}</span>
              <span>{result.model}</span>
              <span>{formatDuration(result.duration_ms)}</span>
              {result.language ? <span>{result.language}</span> : null}
              <span>{result.persisted ? 'Saved to your account' : 'Not saved'}</span>
            </div>
            <label htmlFor="transcript-review" className="label">
              Review and edit before sending
            </label>
            <textarea
              id="transcript-review"
              className="input audio-transcript-editor"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              rows={8}
            />
            <div className="audio-actions">
              <button type="button" className="btn-primary" onClick={() => onUseInChat(draft.trim())} disabled={!draft.trim()}>
                <MessageSquarePlus size={14} />
                Use in chat
              </button>
              <button type="button" className="btn-ghost" onClick={() => void copy()} disabled={!draft}>
                {copied ? <Check size={14} /> : <Clipboard size={14} />}
                {copied ? 'Copied' : 'Copy'}
              </button>
              <button type="button" className="btn-ghost" onClick={download} disabled={!draft}>
                <Download size={14} />
                Download .txt
              </button>
            </div>
            {result.segments.length > 0 ? (
              <details className="audio-segments">
                <summary>Timestamps ({result.segments.length})</summary>
                <ul>
                  {result.segments.map((segment, index) => (
                    <li key={`${segment.start_ms}-${index}`}>
                      <span>{formatDuration(segment.start_ms)}</span>
                      <span>{segment.text}</span>
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
          </div>
        ) : null}

        <div className="settings-row audio-persist-row">
          <div>
            <p className="label m-0">Save transcripts to my account</p>
            <p>
              Off by default. Audio is never stored. When on and signed in, only the transcript
              text is saved with your account. You can delete it below.
            </p>
          </div>
          <button
            type="button"
            className="toggle"
            data-on={persist && Boolean(token)}
            aria-pressed={persist && Boolean(token)}
            aria-label="Save transcripts to my account"
            disabled={!token}
            onClick={() => setPersist((current) => !current)}
          />
        </div>
        {!token ? (
          <p className="audio-hint">Sign in to store transcript history. Transcription itself works without an account.</p>
        ) : null}
      </section>

      <aside className="audio-panel audio-history" aria-labelledby="transcript-history-title">
        <div className="audio-panel-head">
          <div>
            <h2 id="transcript-history-title">Transcript history</h2>
            <p>Saved transcripts follow your account ownership and can be deleted at any time.</p>
          </div>
        </div>
        {!token ? (
          <p className="audio-hint">Sign in to keep a transcript history.</p>
        ) : !historyEnabled ? (
          <p className="audio-hint">Transcript persistence is not configured on this server.</p>
        ) : history.length === 0 ? (
          <p className="audio-hint">No saved transcripts yet.</p>
        ) : (
          <ul className="audio-history-list">
            {history.map((item) => (
              <li key={item.id}>
                <div className="audio-history-head">
                  <span>{new Date(item.created_at).toLocaleString()}</span>
                  <span>{formatDuration(item.duration_ms)}</span>
                </div>
                <p>{item.text.length > 180 ? `${item.text.slice(0, 180)}…` : item.text}</p>
                <div className="audio-history-foot">
                  <span>
                    {item.provider} · {formatBytes(item.size_bytes)}
                  </span>
                  <span className="flex gap-1">
                    <button
                      type="button"
                      className="icon-btn !h-6 !w-6"
                      onClick={() => onUseInChat(item.text)}
                      aria-label="Use this transcript in chat"
                      title="Use in chat"
                    >
                      <MessageSquarePlus size={12} />
                    </button>
                    <button
                      type="button"
                      className="icon-btn !h-6 !w-6"
                      onClick={() => void remove(item.id)}
                      aria-label="Delete transcript"
                      title="Delete transcript"
                    >
                      <Trash2 size={12} />
                    </button>
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
        {historyError ? (
          <p className="audio-error" role="alert">
            {historyError}
          </p>
        ) : null}
      </aside>
    </div>
  );
}
