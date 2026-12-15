import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AudioWorkspace } from '@/components/audio/AudioWorkspace';
import { SpeechWorkspace } from '@/components/audio/SpeechWorkspace';
import { TranscriptionWorkspace } from '@/components/audio/TranscriptionWorkspace';
import { AuthProvider } from '@/hooks/useAuth';
import { SettingsProvider } from '@/hooks/useSettings';
import type { AudioModelInfo, AudioModelsResponse } from '@/lib/audio';

const routerPush = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: routerPush }),
}));

const transcriptionModel: AudioModelInfo = {
  id: 'groq/whisper-large-v3',
  label: 'Groq whisper-large-v3',
  task: 'transcription',
  provider: 'groq',
  remote_model: 'whisper-large-v3',
  execution_mode: 'hosted',
  available: true,
  unavailable_reason: null,
  formats: ['wav', 'mp3'],
  output_formats: [],
  max_upload_mb: 25,
  max_duration_seconds: 600,
  max_text_chars: null,
  voices: [],
  languages: [],
  verification: 'provider_documented',
  local_runtime: null,
  restrictions: ['Audio is sent to Groq for transcription.'],
  pricing_note: null,
};

const speechModel: AudioModelInfo = {
  id: 'groq/canopylabs/orpheus-v1-english',
  label: 'Groq orpheus-v1-english',
  task: 'speech',
  provider: 'groq',
  remote_model: 'canopylabs/orpheus-v1-english',
  execution_mode: 'hosted',
  available: true,
  unavailable_reason: null,
  formats: [],
  output_formats: ['wav'],
  max_upload_mb: null,
  max_duration_seconds: null,
  max_text_chars: 200,
  voices: [
    { id: 'autumn', label: 'Autumn', language: 'en', description: 'English voice' },
    { id: 'diana', label: 'Diana', language: 'en', description: 'English voice' },
  ],
  languages: ['en'],
  verification: 'provider_documented',
  local_runtime: null,
  restrictions: ['Orpheus accepts at most 200 characters per request.'],
  pricing_note: null,
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function installBrowserStubs() {
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(() => 'blob:mock-audio'),
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(),
  });
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    writable: true,
    value: { getUserMedia: vi.fn() },
  });
  Object.defineProperty(HTMLMediaElement.prototype, 'play', {
    configurable: true,
    writable: true,
    value: vi.fn().mockResolvedValue(undefined),
  });
}

function wavFile(name = 'clip.wav'): File {
  return new File([new Uint8Array([82, 73, 70, 70])], name, { type: 'audio/wav' });
}

beforeEach(() => {
  installBrowserStubs();
  routerPush.mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Transcription workspace', () => {
  it('loads history, previews a file, waits for confirmation, edits and deletes', async () => {
    let resolveTranscription!: (response: Response) => void;
    const pendingTranscription = new Promise<Response>((resolve) => {
      resolveTranscription = resolve;
    });
    let postCount = 0;
    let lastForm: FormData | null = null;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';
      if (url.includes('/api/v1/audio/transcriptions?') && method === 'GET') {
        return jsonResponse({
          persistence_enabled: true,
          items: [
            {
              id: 'history-1',
              text: 'Saved earlier transcript',
              model: 'groq/whisper-large-v3',
              provider: 'groq',
              language: 'english',
              duration_ms: 500,
              size_bytes: 1024,
              created_at: '2026-12-15T10:00:00.000Z',
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/audio/transcriptions') && method === 'POST') {
        postCount += 1;
        lastForm = init?.body as FormData;
        return pendingTranscription;
      }
      if (url.includes('/api/v1/audio/transcriptions/history-1') && method === 'DELETE') {
        return new Response(null, { status: 204 });
      }
      throw new Error(`Unexpected request ${method} ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);
    const onUseInChat = vi.fn();

    render(
      <SettingsProvider>
        <TranscriptionWorkspace
          token="token-a"
          models={[transcriptionModel]}
          maxMb={25}
          maxSeconds={600}
          onUseInChat={onUseInChat}
        />
      </SettingsProvider>,
    );

    expect(await screen.findByText('Saved earlier transcript')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Transcribe a recording' })).toBeInTheDocument();

    const input = screen.getByLabelText('Upload an audio file');
    fireEvent.change(input, { target: { files: [wavFile('clip.wav')] } });
    expect(await screen.findByLabelText('Audio preview')).toBeInTheDocument();
    expect(screen.getByText('clip.wav')).toBeInTheDocument();
    // Selecting a file does not upload it.
    expect(postCount).toBe(0);

    fireEvent.click(screen.getByRole('button', { name: 'Transcribe' }));
    expect(screen.getByRole('button', { name: /Transcribing/ })).toBeDisabled();
    expect(postCount).toBe(1);
    const submittedForm = lastForm as FormData | null;
    expect(submittedForm?.get('persist')).toBe('false');
    expect(submittedForm?.get('model')).toBe('groq/whisper-large-v3');

    resolveTranscription(
      jsonResponse({
        persisted: false,
        text: 'hello from test',
        model: 'groq/whisper-large-v3',
        provider: 'groq',
        language: 'english',
        duration_ms: 500,
        segments: [],
      }),
    );
    const editor = await screen.findByLabelText('Review and edit before sending');
    expect(editor).toHaveValue('hello from test');

    fireEvent.change(editor, { target: { value: 'edited transcript' } });
    fireEvent.click(screen.getByRole('button', { name: /Use in chat/ }));
    expect(onUseInChat).toHaveBeenCalledWith('edited transcript');
    // Chat submission required an explicit click after review.
    expect(postCount).toBe(1);

    fireEvent.click(screen.getByRole('button', { name: 'Delete transcript' }));
    await waitFor(() => {
      expect(screen.queryByText('Saved earlier transcript')).not.toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/api/v1/audio/transcriptions/history-1'),
      expect.objectContaining({ method: 'DELETE' }),
    );
  });

  it('rejects an oversized file before upload', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/audio/transcriptions')) {
        return jsonResponse({ persistence_enabled: true, items: [] });
      }
      throw new Error(`Unexpected request ${init?.method ?? 'GET'} ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <SettingsProvider>
        <TranscriptionWorkspace
          token={null}
          models={[transcriptionModel]}
          maxMb={1}
          maxSeconds={600}
          onUseInChat={() => undefined}
        />
      </SettingsProvider>,
    );

    const bigFile = new File([new Uint8Array(1024 * 1024 + 1)], 'big.wav', {
      type: 'audio/wav',
    });
    fireEvent.change(screen.getByLabelText('Upload an audio file'), {
      target: { files: [bigFile] },
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('Audio must be 1 MB or smaller.');
    expect(screen.queryByLabelText('Audio preview')).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('shows a provider error and lets the user retry', async () => {
    let postCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';
      if (url.includes('/api/v1/audio/transcriptions') && method === 'POST') {
        postCount += 1;
        if (postCount === 1) {
          return jsonResponse(
            { error: { code: 'audio_transcription_failed', message: 'Transcription failed. Try again.' } },
            502,
          );
        }
        return jsonResponse({
          persisted: false,
          text: 'recovered transcript',
          model: 'groq/whisper-large-v3',
          provider: 'groq',
          segments: [],
        });
      }
      throw new Error(`Unexpected request ${method} ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <SettingsProvider>
        <TranscriptionWorkspace
          token={null}
          models={[transcriptionModel]}
          maxMb={25}
          maxSeconds={600}
          onUseInChat={() => undefined}
        />
      </SettingsProvider>,
    );

    fireEvent.change(screen.getByLabelText('Upload an audio file'), {
      target: { files: [wavFile('retry.wav')] },
    });
    await screen.findByLabelText('Audio preview');

    fireEvent.click(screen.getByRole('button', { name: 'Transcribe' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Transcription failed. Try again.');
    // Preview stays available so the user can retry.
    expect(screen.getByLabelText('Audio preview')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Transcribe' }));
    expect(await screen.findByDisplayValue('recovered transcript')).toBeInTheDocument();
    expect(postCount).toBe(2);
  });

  it('explains microphone permission denial without uploading anything', async () => {
    const getUserMedia = vi.fn().mockRejectedValue(
      Object.assign(new Error('denied'), { name: 'NotAllowedError' }),
    );
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      writable: true,
      value: { getUserMedia },
    });
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);

    render(
      <SettingsProvider>
        <TranscriptionWorkspace
          token={null}
          models={[transcriptionModel]}
          maxMb={25}
          maxSeconds={600}
          onUseInChat={() => undefined}
        />
      </SettingsProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Record' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('permission was denied');
    expect(getUserMedia).toHaveBeenCalledOnce();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('Speech workspace', () => {
  it('generates speech, shows the player and download control', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';
      if (url.includes('/api/v1/audio/voices') && method === 'GET') {
        return jsonResponse({
          model: speechModel.id,
          voices: speechModel.voices,
        });
      }
      if (url.endsWith('/api/v1/audio/speech') && method === 'POST') {
        return new Response(new Uint8Array([1, 2, 3]), {
          status: 200,
          headers: {
            'Content-Type': 'audio/wav',
            'X-Audio-Provider': 'groq',
            'X-Audio-Model': speechModel.id,
            'X-Audio-Duration-Ms': '900',
          },
        });
      }
      throw new Error(`Unexpected request ${method} ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <SettingsProvider>
        <SpeechWorkspace token={null} models={[speechModel]} />
      </SettingsProvider>,
    );

    fireEvent.change(screen.getByLabelText(/^Text/), { target: { value: 'hello speech' } });
    fireEvent.click(screen.getByRole('button', { name: /Generate speech/ }));

    const player = await screen.findByLabelText('Generated speech');
    expect(player).toBeInTheDocument();
    expect(screen.getByText('Download audio')).toBeInTheDocument();
    expect(screen.getByText('audio/wav')).toBeInTheDocument();
    const postCall = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST');
    expect(postCall).toBeTruthy();
    expect(String(postCall?.[1]?.body)).toContain('"text":"hello speech"');
  });

  it('shows a speech error and retries with the Retry button', async () => {
    let postCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';
      if (url.includes('/api/v1/audio/voices') && method === 'GET') {
        return jsonResponse({ model: speechModel.id, voices: speechModel.voices });
      }
      if (url.endsWith('/api/v1/audio/speech') && method === 'POST') {
        postCount += 1;
        if (postCount === 1) {
          return jsonResponse(
            { error: { code: 'provider_unavailable', message: 'Speech provider is busy.' } },
            503,
          );
        }
        return new Response(new Uint8Array([4, 5, 6]), {
          status: 200,
          headers: {
            'Content-Type': 'audio/wav',
            'X-Audio-Provider': 'groq',
            'X-Audio-Model': speechModel.id,
          },
        });
      }
      throw new Error(`Unexpected request ${method} ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <SettingsProvider>
        <SpeechWorkspace token={null} models={[speechModel]} />
      </SettingsProvider>,
    );

    fireEvent.change(screen.getByLabelText(/^Text/), { target: { value: 'retry speech' } });
    fireEvent.click(screen.getByRole('button', { name: /Generate speech/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Speech provider is busy.');

    fireEvent.click(screen.getByRole('button', { name: /Retry/ }));
    expect(await screen.findByLabelText('Generated speech')).toBeInTheDocument();
    expect(postCount).toBe(2);
  });
});

describe('Audio page shell', () => {
  it('renders the audio workspace tabs and model data', async () => {
    const modelsPayload: AudioModelsResponse = {
      audio_enabled: true,
      configured: { groq: true, xai: false, gemini: false, huggingface: false },
      supported_formats: ['wav', 'mp3'],
      max_upload_mb: 25,
      max_duration_seconds: 600,
      models: [transcriptionModel, speechModel],
      recommendations: [],
      preference: { execution: 'balanced', cost: 'balanced' },
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/audio/models')) {
        return jsonResponse(modelsPayload);
      }
      throw new Error(`Unexpected request ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <AuthProvider>
        <SettingsProvider>
          <AudioWorkspace />
        </SettingsProvider>
      </AuthProvider>,
    );

    expect(await screen.findByRole('heading', { name: 'Audio workspace' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Transcribe/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Speak/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Audio models/ })).toBeInTheDocument();
    expect(await screen.findByLabelText('Model')).toHaveValue('groq/whisper-large-v3');
  });
});
