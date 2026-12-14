'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { Download, RefreshCw, Save, Sparkles, Volume2 } from 'lucide-react';
import { api } from '@/lib/api';
import {
  audioModelOptionLabel,
  formatDuration,
  type AudioModelInfo,
  type AudioVoice,
  type SpeechAudio,
} from '@/lib/audio';
import { useSettings } from '@/hooks/useSettings';

export function SpeechWorkspace({
  token,
  models,
}: {
  token: string | null;
  models: AudioModelInfo[];
}) {
  const { settings, update } = useSettings();
  const available = useMemo(() => models.filter((model) => model.available), [models]);
  const [modelChoice, setModelChoice] = useState('');
  const [voiceChoice, setVoiceChoice] = useState('');
  const [languageChoice, setLanguageChoice] = useState('');
  const [providerVoices, setProviderVoices] = useState<{ model: string; voices: AudioVoice[] } | null>(
    null,
  );
  const [text, setText] = useState('');
  const [style, setStyle] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SpeechAudio | null>(null);
  const [resultUrl, setResultUrl] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const audioRef = useRef<HTMLAudioElement>(null);

  const defaultModel = available.some((item) => item.id === settings.audioDefaultSpeechModel)
    ? settings.audioDefaultSpeechModel
    : available[0]?.id ?? '';
  const model = available.some((item) => item.id === modelChoice) ? modelChoice : defaultModel;
  const selected = available.find((item) => item.id === model) ?? null;
  const voices =
    providerVoices?.model === model ? providerVoices.voices : selected?.voices ?? [];
  const defaultVoice = voices.some((item) => item.id === settings.audioDefaultVoice)
    ? settings.audioDefaultVoice
    : voices[0]?.id ?? '';
  const voice = voices.some((item) => item.id === voiceChoice) ? voiceChoice : defaultVoice;
  const languages = selected?.languages ?? [];
  const defaultLanguage = languages.includes('en') ? 'en' : languages[0] ?? '';
  const language = languages.includes(languageChoice) ? languageChoice : defaultLanguage;

  useEffect(() => {
    let active = true;
    if (!selected?.available) return;
    // The provider voice list is authoritative; metadata requests are rate
    // limited and never make the workspace unusable when they fail.
    api
      .audioVoices(selected.id, token)
      .then((data) => {
        if (!active || data.voices.length === 0) return;
        setProviderVoices({ model: selected.id, voices: data.voices });
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [selected, token]);

  useEffect(() => {
    return () => {
      if (resultUrl) URL.revokeObjectURL(resultUrl);
    };
  }, [resultUrl]);

  const generate = async () => {
    if (!model || !text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const data = await api.synthesizeSpeech(
        {
          text: text.trim(),
          model,
          voice: voice || null,
          language: language || null,
          style: style.trim() || null,
          output_format: 'wav',
        },
        token,
      );
      setResult(data);
      if (resultUrl) URL.revokeObjectURL(resultUrl);
      setResultUrl(URL.createObjectURL(data.blob));
      window.setTimeout(() => void audioRef.current?.play().catch(() => undefined), 50);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const retry = () => void generate();

  const download = () => {
    if (!resultUrl || !result) return;
    const anchor = document.createElement('a');
    const extension = result.mime.includes('mpeg') ? 'mp3' : 'wav';
    anchor.href = resultUrl;
    anchor.download = `emberline-speech.${extension}`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  };

  const saveDefault = () => {
    update({ audioDefaultSpeechModel: model, audioDefaultVoice: voice });
    setSaved(true);
    window.setTimeout(() => setSaved(false), 1500);
  };

  const maxChars = selected?.max_text_chars ?? 8000;

  return (
    <div className="audio-columns">
      <section className="audio-panel" aria-labelledby="speech-title">
        <div className="audio-panel-head">
          <div>
            <h2 id="speech-title">Generate speech</h2>
            <p>Only voices documented or returned by the selected provider are offered.</p>
          </div>
          <span className="audio-privacy">Text only · no audio retained</span>
        </div>

        {available.length === 0 ? (
          <div className="notice" role="status">
            No hosted speech model is configured. Add a Groq, xAI or Gemini server key to enable
            text-to-speech.
          </div>
        ) : null}

        <div className="audio-fields">
          <div className="field !mt-0 audio-field-wide">
            <label htmlFor="speech-model">Model</label>
            <select
              id="speech-model"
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
            <label htmlFor="speech-voice">Voice</label>
            <select
              id="speech-voice"
              className="input"
              value={voice}
              onChange={(event) => setVoiceChoice(event.target.value)}
              disabled={busy || voices.length === 0}
            >
              {voices.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                  {item.language ? ` · ${item.language}` : ''}
                  {item.description ? ` · ${item.description}` : ''}
                </option>
              ))}
            </select>
          </div>
          {selected?.languages.length ? (
            <div className="field !mt-0">
              <label htmlFor="speech-language">Language</label>
              <select
                id="speech-language"
                className="input"
                value={language}
                onChange={(event) => setLanguageChoice(event.target.value)}
                disabled={busy}
              >
                {selected.languages.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <div className="field !mt-0">
            <label htmlFor="speech-style">Style direction (optional)</label>
            <input
              id="speech-style"
              className="input"
              placeholder="Warm, measured, calm"
              maxLength={300}
              value={style}
              onChange={(event) => setStyle(event.target.value)}
              disabled={busy}
            />
          </div>
          <div className="field !mt-0 audio-field-wide">
            <label htmlFor="speech-text">
              Text <span className="text-[var(--faint)]">({text.length}/{maxChars})</span>
            </label>
            <textarea
              id="speech-text"
              className="input audio-transcript-editor"
              rows={7}
              maxLength={maxChars}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Type the words Emberline should speak."
              disabled={busy}
            />
          </div>
        </div>

        <div className="audio-actions">
          <button
            type="button"
            className="btn-primary"
            onClick={() => void generate()}
            disabled={busy || !model || !text.trim()}
          >
            <Sparkles size={14} />
            {busy ? 'Generating…' : 'Generate speech'}
          </button>
          {selected ? (
            <button type="button" className="btn-ghost" onClick={saveDefault} disabled={!voice}>
              <Save size={14} />
              {saved ? 'Saved as default' : 'Save voice as default'}
            </button>
          ) : null}
        </div>

        {error ? (
          <div className="audio-error" role="alert">
            <span>{error}</span>
            <button type="button" className="btn-ghost" onClick={retry} disabled={busy}>
              <RefreshCw size={13} />
              Retry
            </button>
          </div>
        ) : null}

        {selected?.restrictions.length ? (
          <ul className="audio-restrictions">
            {selected.restrictions.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ) : null}
      </section>

      <aside className="audio-panel" aria-labelledby="speech-player-title">
        <div className="audio-panel-head">
          <div>
            <h2 id="speech-player-title">Player</h2>
            <p>Listen or download the generated audio. Nothing is stored on the server.</p>
          </div>
        </div>
        {result && resultUrl ? (
          <div className="audio-player">
            <div className="audio-player-icon" aria-hidden="true">
              <Volume2 size={18} />
            </div>
            <audio ref={audioRef} controls src={resultUrl} aria-label="Generated speech" className="w-full" />
            <div className="audio-result-meta">
              <span>{result.provider || 'provider'}</span>
              <span>{result.model || model}</span>
              {result.durationMs ? <span>{formatDuration(result.durationMs)}</span> : null}
              <span>{result.mime}</span>
            </div>
            <div className="audio-actions">
              <button type="button" className="btn-ghost" onClick={download}>
                <Download size={14} />
                Download audio
              </button>
              <button type="button" className="btn-ghost" onClick={retry} disabled={busy}>
                <RefreshCw size={14} />
                Generate again
              </button>
            </div>
          </div>
        ) : (
          <p className="audio-hint">Generated audio appears here with a player and download control.</p>
        )}
        <div className="notice mt-4">
          Speech is generated separately from chat. The audio is not sent to a text model and is not
          used to judge model quality or accuracy.
        </div>
      </aside>
    </div>
  );
}
