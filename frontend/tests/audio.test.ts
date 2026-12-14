import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/lib/api';
import {
  audioModelOptionLabel,
  formatBytes,
  formatDuration,
  friendlyMicError,
  isSupportedAudioFile,
  type AudioModelInfo,
} from '@/lib/audio';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('audio display helpers', () => {
  it('formats duration and bytes without inventing data', () => {
    expect(formatDuration(500)).toBe('0.5s');
    expect(formatDuration(65_000)).toBe('1m 05s');
    expect(formatDuration(null)).toBe('—');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1024 * 1024 * 2)).toBe('2.0 MB');
  });

  it('accepts only documented audio extensions', () => {
    expect(isSupportedAudioFile(new File(['x'], 'clip.wav'))).toBe(true);
    expect(isSupportedAudioFile(new File(['x'], 'clip.ogg'))).toBe(true);
    expect(isSupportedAudioFile(new File(['x'], 'notes.pdf'))).toBe(false);
  });

  it('explains microphone denial without claiming a device exists', () => {
    expect(friendlyMicError({ name: 'NotAllowedError' })).toContain('permission was denied');
    expect(friendlyMicError({ name: 'NotFoundError' })).toContain('No microphone was found');
  });

  it('labels unavailable models in the selector', () => {
    const model = {
      id: 'groq/whisper-large-v3',
      label: 'Groq whisper-large-v3',
      provider: 'groq',
      available: false,
    } as AudioModelInfo;
    expect(audioModelOptionLabel(model)).toContain('unavailable');
  });
});

describe('audio API client', () => {
  it('posts multipart transcription with an explicit model and no retention by default', async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      const form = init?.body as FormData;
      expect(form.get('file')).toBeInstanceOf(File);
      expect(form.get('model')).toBe('groq/whisper-large-v3');
      expect(form.get('persist')).toBe('false');
      return new Response(
        JSON.stringify({
          persisted: false,
          text: 'hello',
          model: 'groq/whisper-large-v3',
          provider: 'groq',
          segments: [],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });
    vi.stubGlobal('fetch', fetchMock);
    const result = await api.transcribeAudio(new File(['audio'], 'clip.wav'), {
      filename: 'clip.wav',
      model: 'groq/whisper-large-v3',
    });
    expect(result.text).toBe('hello');
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it('returns speech bytes and provider headers', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(new Uint8Array([1, 2, 3]), {
          status: 200,
          headers: {
            'Content-Type': 'audio/wav',
            'X-Audio-Model': 'groq/canopylabs/orpheus-v1-english',
            'X-Audio-Provider': 'groq',
            'X-Audio-Duration-Ms': '900',
          },
        }),
      ),
    );
    const result = await api.synthesizeSpeech({
      text: 'hello',
      model: 'groq/canopylabs/orpheus-v1-english',
      voice: 'autumn',
    });
    expect(result.provider).toBe('groq');
    expect(result.durationMs).toBe(900);
    expect(result.blob.size).toBe(3);
  });

  it('surfaces a sanitised provider error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({ error: { code: 'audio_model_unavailable', message: 'Unavailable.' } }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );
    await expect(api.synthesizeSpeech({ text: 'hello', model: 'x' })).rejects.toMatchObject({
      code: 'audio_model_unavailable',
      status: 400,
    });
  });
});
