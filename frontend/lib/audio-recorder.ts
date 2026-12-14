/**
 * Explicit WAV microphone recorder.
 *
 * The browser sends a real WAV container instead of relying on MediaRecorder's
 * browser-specific WebM/Opus output. Nothing is transmitted until the user
 * submits the recording, and stopping without submitting discards every sample.
 */

const TARGET_CHANNELS = 1;

function mergeChunks(chunks: Float32Array[]): Float32Array {
  const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
  const merged = new Float32Array(length);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.length;
  }
  return merged;
}

function encodeWav(chunks: Float32Array[], sampleRate: number): Blob {
  const samples = mergeChunks(chunks);
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeText = (offset: number, text: string) => {
    for (let index = 0; index < text.length; index += 1) {
      view.setUint8(offset + index, text.charCodeAt(index));
    }
  };
  writeText(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeText(8, 'WAVE');
  writeText(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, TARGET_CHANNELS, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * TARGET_CHANNELS * 2, true);
  view.setUint16(32, TARGET_CHANNELS * 2, true);
  view.setUint16(34, 16, true);
  writeText(36, 'data');
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let index = 0; index < samples.length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(offset, value < 0 ? value * 0x8000 : value * 0x7fff, true);
    offset += 2;
  }
  return new Blob([buffer], { type: 'audio/wav' });
}

export class WavRecorder {
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private processor: ScriptProcessorNode | null = null;
  private gain: GainNode | null = null;
  private chunks: Float32Array[] = [];
  private latest: Float32Array | null = null;
  private activeSince: number | null = null;
  private elapsedMs = 0;
  private paused = false;
  private recording = false;

  get isRecording(): boolean {
    return this.recording;
  }

  get isPaused(): boolean {
    return this.paused;
  }

  async start(): Promise<void> {
    if (this.recording) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      throw Object.assign(new Error('This browser does not support microphone capture.'), {
        name: 'NotSupportedError',
      });
    }
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: TARGET_CHANNELS,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    const Context = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Context) {
      stream.getTracks().forEach((track) => track.stop());
      throw Object.assign(new Error('Web Audio is not available in this browser.'), {
        name: 'NotSupportedError',
      });
    }
    const context = new Context();
    await context.resume().catch(() => undefined);
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(4096, TARGET_CHANNELS, TARGET_CHANNELS);
    const gain = context.createGain();
    gain.gain.value = 0;
    processor.onaudioprocess = (event) => {
      const input = event.inputBuffer.getChannelData(0);
      this.latest = new Float32Array(input);
      if (this.recording && !this.paused) {
        this.chunks.push(new Float32Array(input));
      }
    };
    source.connect(processor);
    processor.connect(gain);
    gain.connect(context.destination);
    this.stream = stream;
    this.context = context;
    this.source = source;
    this.processor = processor;
    this.gain = gain;
    this.chunks = [];
    this.elapsedMs = 0;
    this.paused = false;
    this.recording = true;
    this.activeSince = performance.now();
  }

  pause(): void {
    if (!this.recording || this.paused) return;
    this.elapsedMs += performance.now() - (this.activeSince ?? performance.now());
    this.activeSince = null;
    this.paused = true;
    this.latest = null;
  }

  resume(): void {
    if (!this.recording || !this.paused) return;
    this.paused = false;
    this.activeSince = performance.now();
  }

  elapsed(): number {
    if (!this.recording) return this.elapsedMs;
    if (this.paused || this.activeSince === null) return this.elapsedMs;
    return this.elapsedMs + (performance.now() - this.activeSince);
  }

  level(): number {
    if (!this.recording || this.paused || !this.latest) return 0;
    let sum = 0;
    for (let index = 0; index < this.latest.length; index += 1) {
      sum += this.latest[index] * this.latest[index];
    }
    const rms = Math.sqrt(sum / Math.max(1, this.latest.length));
    return Math.max(0, Math.min(1, rms * 6));
  }

  async stop(): Promise<Blob | null> {
    if (!this.recording) return null;
    if (!this.paused && this.activeSince !== null) {
      this.elapsedMs += performance.now() - this.activeSince;
    }
    this.activeSince = null;
    this.recording = false;
    const chunks = this.chunks;
    const context = this.context;
    const sampleRate = context?.sampleRate || 48000;
    this.teardown();
    if (chunks.length === 0) return null;
    return encodeWav(chunks, sampleRate);
  }

  cancel(): void {
    this.recording = false;
    this.activeSince = null;
    this.chunks = [];
    this.latest = null;
    this.elapsedMs = 0;
    this.paused = false;
    this.teardown();
  }

  private teardown(): void {
    if (this.processor) this.processor.onaudioprocess = null;
    this.processor?.disconnect();
    this.source?.disconnect();
    this.gain?.disconnect();
    this.stream?.getTracks().forEach((track) => track.stop());
    if (this.context && this.context.state !== 'closed') void this.context.close();
    this.processor = null;
    this.source = null;
    this.gain = null;
    this.stream = null;
    this.context = null;
  }
}

/** Read duration from a decoded browser media element. Never uploads anything. */
export function audioDuration(file: Blob): Promise<number | null> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const element = document.createElement('audio');
    const finish = (value: number | null) => {
      URL.revokeObjectURL(url);
      element.remove();
      resolve(value);
    };
    element.preload = 'metadata';
    element.onloadedmetadata = () => {
      finish(Number.isFinite(element.duration) ? element.duration : null);
    };
    element.onerror = () => finish(null);
    element.src = url;
  });
}
