'use client';

import { useEffect, useRef, useState } from 'react';
import { Circle, Mic, Pause, Play, Square, Trash2, Upload } from 'lucide-react';
import { WavRecorder } from '@/lib/audio-recorder';
import { AUDIO_ACCEPT, formatBytes, formatClock, friendlyMicError } from '@/lib/audio';

export function AudioRecorder({
  onTranscribe,
  busy,
  maxSeconds,
  maxMb,
  disabled,
}: {
  onTranscribe: (file: Blob, filename: string) => Promise<boolean>;
  busy: boolean;
  maxSeconds: number;
  maxMb: number;
  disabled?: boolean;
}) {
  const recorder = useRef<WavRecorder | null>(null);
  const timer = useRef<number | null>(null);
  const [state, setState] = useState<'idle' | 'recording' | 'paused' | 'review'>('idle');
  const [elapsed, setElapsed] = useState(0);
  const [level, setLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ blob: Blob; url: string; name: string; duration: number } | null>(
    null,
  );
  const fileRef = useRef<HTMLInputElement>(null);

  const clearPreview = () => {
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return null;
    });
  };

  const stopTimer = () => {
    if (timer.current) window.clearInterval(timer.current);
    timer.current = null;
  };

  const finish = async (recorderInstance: WavRecorder) => {
    stopTimer();
    const audioSeconds = recorderInstance.elapsed() / 1000;
    const blob = await recorderInstance.stop();
    recorder.current = null;
    if (!blob) {
      setState('idle');
      setError('Nothing was captured. Hold the microphone a little longer.');
      return;
    }
    clearPreview();
    const url = URL.createObjectURL(blob);
    setPreview({ blob, url, name: 'recording.wav', duration: audioSeconds });
    setState('review');
    setElapsed(audioSeconds);
    setLevel(0);
  };

  const startTimer = () => {
    stopTimer();
    timer.current = window.setInterval(() => {
      const instance = recorder.current;
      if (!instance) return;
      const seconds = instance.elapsed() / 1000;
      setElapsed(seconds);
      setLevel(instance.level());
      if (seconds >= maxSeconds) void finish(instance);
    }, 100);
  };

  const start = async () => {
    setError(null);
    clearPreview();
    const instance = new WavRecorder();
    try {
      await instance.start();
      recorder.current = instance;
      setState('recording');
      setElapsed(0);
      startTimer();
    } catch (cause) {
      instance.cancel();
      setError(friendlyMicError(cause));
      setState('idle');
    }
  };

  const pause = () => {
    recorder.current?.pause();
    setState('paused');
    setLevel(0);
  };

  const resume = () => {
    recorder.current?.resume();
    setState('recording');
  };

  const stop = async () => {
    if (recorder.current) await finish(recorder.current);
  };

  const discard = () => {
    recorder.current?.cancel();
    recorder.current = null;
    stopTimer();
    clearPreview();
    setPreview(null);
    setElapsed(0);
    setLevel(0);
    setState('idle');
  };

  useEffect(() => {
    return () => {
      recorder.current?.cancel();
      recorder.current = null;
      if (timer.current) window.clearInterval(timer.current);
      setPreview((current) => {
        if (current) URL.revokeObjectURL(current.url);
        return null;
      });
    };
  }, []);

  const upload = (file: File | undefined) => {
    if (!file) return;
    setError(null);
    if (file.size > maxMb * 1024 * 1024) {
      setError(`Audio must be ${maxMb} MB or smaller.`);
      if (fileRef.current) fileRef.current.value = '';
      return;
    }
    recorder.current?.cancel();
    recorder.current = null;
    stopTimer();
    clearPreview();
    const url = URL.createObjectURL(file);
    setPreview({ blob: file, url, name: file.name, duration: 0 });
    setState('review');
    setElapsed(0);
    if (fileRef.current) fileRef.current.value = '';
  };

  const submit = async () => {
    if (!preview) return;
    setError(null);
    let accepted = false;
    try {
      accepted = await onTranscribe(preview.blob, preview.name);
    } catch (cause) {
      setError((cause as Error).message || 'Transcription failed. Try again.');
      return;
    }
    if (accepted) {
      clearPreview();
      setPreview(null);
      setState('idle');
      setElapsed(0);
    }
  };

  const recording = state === 'recording' || state === 'paused';

  return (
    <div className="audio-recorder" aria-live="polite">
      <div className="audio-recorder-stage">
        <div className={`audio-record-orb ${state === 'recording' ? 'recording' : ''}`} aria-hidden="true">
          <Mic size={20} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {state === 'recording' ? <span className="audio-live-dot" aria-hidden="true" /> : null}
            <p className="audio-record-title">
              {state === 'idle'
                ? 'Record a voice note'
                : state === 'recording'
                  ? 'Recording'
                  : state === 'paused'
                    ? 'Paused'
                    : 'Ready to transcribe'}
            </p>
          </div>
          <p className="audio-record-hint">
            {state === 'idle'
              ? `Microphone access is requested only when you press record. Up to ${Math.round(maxSeconds / 60)} minutes, ${maxMb} MB. Nothing is uploaded until you choose Transcribe.`
              : state === 'review'
                ? 'Review the audio, then transcribe it. The recording is discarded after the request unless you explicitly save the transcript.'
                : 'The indicator stays visible while the microphone is active.'}
          </p>
          <div className="audio-level" aria-label="Microphone level">
            {Array.from({ length: 12 }).map((_, index) => (
              <span
                key={index}
                data-on={state === 'recording' && level * 12 > index}
                style={{ height: `${6 + Math.min(12, index) * 1.2}px` }}
              />
            ))}
            <span className="audio-clock">{formatClock(elapsed)}</span>
          </div>
        </div>
      </div>

      {preview ? (
        <div className="audio-preview">
          <audio controls src={preview.url} preload="metadata" aria-label="Audio preview" />
          <div className="audio-preview-meta">
            <span>{preview.name}</span>
            <span>{formatBytes(preview.blob.size)}</span>
          </div>
        </div>
      ) : null}

      <div className="audio-actions">
        {state === 'idle' ? (
          <>
            <button type="button" className="btn-primary" onClick={() => void start()} disabled={busy || disabled}>
              <Mic size={14} />
              Record
            </button>
            <button
              type="button"
              className="btn-ghost"
              onClick={() => fileRef.current?.click()}
              disabled={busy || disabled}
            >
              <Upload size={14} />
              Upload audio
            </button>
          </>
        ) : recording ? (
          <>
            {state === 'recording' ? (
              <button type="button" className="btn-ghost" onClick={pause}>
                <Pause size={14} />
                Pause
              </button>
            ) : (
              <button type="button" className="btn-ghost" onClick={resume}>
                <Play size={14} />
                Resume
              </button>
            )}
            <button type="button" className="btn-primary" onClick={() => void stop()}>
              <Square size={13} fill="currentColor" />
              Stop
            </button>
            <button type="button" className="btn-ghost" onClick={discard}>
              <Trash2 size={14} />
              Discard
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn-primary" onClick={() => void submit()} disabled={busy}>
              <Circle size={12} fill="currentColor" />
              {busy ? 'Transcribing…' : 'Transcribe'}
            </button>
            <button type="button" className="btn-ghost" onClick={discard} disabled={busy}>
              <Trash2 size={14} />
              Discard
            </button>
          </>
        )}
        <input
          ref={fileRef}
          type="file"
          accept={AUDIO_ACCEPT}
          className="sr-only"
          aria-label="Upload an audio file"
          onChange={(event) => upload(event.target.files?.[0])}
        />
      </div>

      {error ? (
        <p className="audio-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
