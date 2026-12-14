/** Phase 9 audio domain types. Audio is separate from chat completions. */

export type AudioTask = 'transcription' | 'speech';

export interface AudioVoice {
  id: string;
  label: string;
  language?: string | null;
  description?: string | null;
}

export interface AudioModelInfo {
  id: string;
  label: string;
  task: AudioTask;
  provider: string;
  remote_model: string;
  execution_mode: string;
  available: boolean;
  unavailable_reason?: string | null;
  formats: string[];
  output_formats: string[];
  max_upload_mb?: number | null;
  max_duration_seconds?: number | null;
  max_text_chars?: number | null;
  voices: AudioVoice[];
  languages: string[];
  verification: string;
  local_runtime?: string | null;
  restrictions: string[];
  pricing_note?: string | null;
}

export interface AudioRecommendation {
  model_id: string;
  task: AudioTask;
  score: number;
  reasons: string[];
  limitations: string[];
  available: boolean;
}

export interface AudioModelsResponse {
  audio_enabled: boolean;
  configured: Record<string, boolean>;
  supported_formats: string[];
  max_upload_mb: number;
  max_duration_seconds: number;
  models: AudioModelInfo[];
  recommendations: AudioRecommendation[];
  preference: { execution: string; cost: string };
}

export interface TranscriptSegment {
  text: string;
  start_ms?: number | null;
  end_ms?: number | null;
}

export interface TranscriptionResponse {
  id?: string | null;
  persisted: boolean;
  text: string;
  model: string;
  provider: string;
  language?: string | null;
  duration_ms?: number | null;
  segments: TranscriptSegment[];
}

export interface TranscriptionSummary {
  id: string;
  text: string;
  model: string;
  provider: string;
  language?: string | null;
  duration_ms?: number | null;
  size_bytes?: number | null;
  created_at: string;
}

export interface TranscriptionListResponse {
  persistence_enabled: boolean;
  items: TranscriptionSummary[];
}

export interface SpeechRequest {
  text: string;
  model?: string | null;
  voice?: string | null;
  language?: string | null;
  output_format?: 'wav' | 'mp3';
  style?: string | null;
}

export interface SpeechAudio {
  blob: Blob;
  mime: string;
  model: string;
  provider: string;
  durationMs?: number;
}

export const AUDIO_ACCEPT = [
  'audio/wav',
  'audio/x-wav',
  'audio/mpeg',
  'audio/mp3',
  'audio/flac',
  'audio/x-flac',
  'audio/ogg',
  'audio/opus',
  'audio/mp4',
  'audio/m4a',
  'audio/x-m4a',
  'audio/webm',
].join(',');

export const AUDIO_EXTENSIONS = ['.wav', '.mp3', '.flac', '.ogg', '.opus', '.m4a', '.mp4', '.webm'];

export function formatDuration(ms?: number | null): string {
  if (!ms || ms < 0) return '—';
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)}s`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return `${minutes}m ${rest.toString().padStart(2, '0')}s`;
}

export function formatClock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(whole / 60);
  return `${minutes}:${(whole % 60).toString().padStart(2, '0')}`;
}

export function formatBytes(bytes?: number | null): string {
  if (!bytes || bytes < 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function isSupportedAudioFile(file: File): boolean {
  const name = file.name.toLowerCase();
  return AUDIO_EXTENSIONS.some((extension) => name.endsWith(extension));
}

export function friendlyMicError(error: unknown): string {
  const value = error as { name?: string; message?: string };
  if (value?.name === 'NotAllowedError' || value?.name === 'SecurityError') {
    return 'Microphone permission was denied. You can still upload an audio file.';
  }
  if (value?.name === 'NotFoundError' || value?.name === 'DevicesNotFoundError') {
    return 'No microphone was found on this device. Upload an audio file instead.';
  }
  if (value?.name === 'NotReadableError' || value?.name === 'TrackStartError') {
    return 'The microphone is busy or unavailable. Close another recording app and try again.';
  }
  return value?.message || 'The microphone could not be started.';
}

export function audioModelOptionLabel(model: AudioModelInfo): string {
  return `${model.label} · ${model.provider}${model.available ? '' : ' · unavailable'}`;
}
