# Emberline Phase 9 Report — Multimodal Audio Intelligence Engine

Date: 2026-12-14. Commit under inspection: `2b24275` ("Add hosted audio
transcription and speech"). The GitHub `main` branch at `834c515` does not
contain this layer; the local working tree holds Phase 3–8.3.2 plus the Phase 9
audio layer. No work was reset, overwritten, committed, pushed or deployed.

## 1. Audio architecture

Audio is a dedicated domain at `backend/app/audio/`, separate from
`ChatProvider` and `/api/v1/chat/stream`.

- `interfaces.py` — `AudioTask` (`transcription`, `speech`), `TranscriptionRequest/Result`,
  `SpeechRequest/Result`, `AudioModelInfo`, `Voice`, `AudioRecommendation`, `AudioInspection`.
- `router.py` (`AudioRouter`) — capability catalogue and exact model resolution.
  A named unavailable model fails with `audio_model_unavailable`; there is no
  silent substitution and no fallback to a default. When no model is named,
  only the operator-configured server default (`AUDIO_DEFAULT_*_MODEL`) is used.
- `validation.py` — byte-level container inspection (see §5).
- `providers/` — one adapter per provider (`base.py`, `groq.py`, `xai.py`,
  `gemini.py`, `huggingface.py`).

Audio model IDs never appear in `GET /api/v1/models` or the chat selector.
Image generation stays on its own path. No second general-purpose model
registry was introduced.

## 2. ASR and transcription support

Endpoint: `POST /api/v1/audio/transcriptions` (multipart: `file`, optional
`model`, `language`, `prompt`, `persist`). Also `GET /api/v1/audio/transcriptions`,
`GET`/`DELETE /api/v1/audio/transcriptions/{id}` (history, owner-scoped).

Transcription adapters:

| Provider | Endpoint | Models |
| --- | --- | --- |
| Groq | `POST https://api.groq.com/openai/v1/audio/transcriptions` (`verbose_json`, `temperature=0`) | `whisper-large-v3`, `whisper-large-v3-turbo` |
| xAI | `POST https://api.x.ai/v1/stt` (multipart, `file` last, `keyterm[]`) | `grok-voice-transcribe-2.0` |
| Hugging Face | `POST https://router.huggingface.co/v1/audio/transcriptions` | only repos in `HF_AUDIO_ALLOWED_MODELS` |

Response: transcript text, detected/requested language, duration, model,
provider, and timestamps **only when the provider returned them** (Groq
segments, xAI words, HF chunks). Speaker labels are never fabricated; no
current adapter returns diarization, so none is claimed.

Validation (`inspect_audio`) checks magic bytes (not extension), declared MIME
agreement, size (`AUDIO_MAX_UPLOAD_MB`, default 25), duration
(`AUDIO_MAX_DURATION_SECONDS`, default 600), sample rate, channels, codec
(WAV PCM/float only) and structural corruption. Supported containers: WAV,
MP3, FLAC, OGG/Opus/Vorbis, M4A/MP4, WebM. Providers are re-checked against
their own documented formats; an uploaded container the selected provider does
not document is rejected by that provider's error mapping.

Progress on the frontend: upload/preview state, "Transcribing…" busy state,
retry via the error panel, copy, `.txt` download, editable transcript,
history search by listing owned transcripts, and delete. Audio is never
retained by default (see §8). Cancellation is by closing the request; the
backend holds a bounded concurrency lease for the duration of the upstream call.

## 3. TTS support

Endpoint: `POST /api/v1/audio/speech` with `{text, model, voice, language,
output_format, style}`. Returns audio bytes with `Cache-Control: no-store`,
`X-Audio-Model`, `X-Audio-Provider`, `X-Content-Type-Options: nosniff` and an
optional `X-Audio-Duration-Ms`. No streaming claim is made.

| Provider | Endpoint | Models | Voices | Limits |
| --- | --- | --- | --- | --- |
| Groq | `POST /openai/v1/audio/speech` | `canopylabs/orpheus-v1-english`, `canopylabs/orpheus-arabic-saudi` | 6 + 6 documented | ≤200 chars, WAV only |
| xAI | `POST /v1/tts`, `GET /v1/tts/voices` | `tts` | live list, documented built-ins as fallback | ≤60,000 chars, `language` required, `wav`/`mp3` |
| Gemini | `POST /v1beta/interactions` (`response_format: audio`, `store: false`) | `gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts` | 30 documented prebuilt | ≤8,000 chars, WAV |

Voices are only those documented in code or returned by the live provider
endpoint; nothing is invented. Text length, voice membership and language are
validated before any network call.

## 4. Provider-by-provider audio capability

| Provider | Transcription | Speech | Audio understanding | Key |
| --- | --- | --- | --- | --- |
| Groq | Yes (Whisper) | Yes (Orpheus) | No | `GROQ_API_KEY` |
| xAI | Yes (`/v1/stt`) | Yes (`/v1/tts`) | No | `XAI_API_KEY` |
| Gemini | No (no ASR adapter) | Yes (Interactions API) | No | `GEMINI_API_KEY` |
| Hugging Face | Yes, allowlist only | No | No | `HF_TOKEN` + `HF_AUDIO_ALLOWED_MODELS` |

No provider is assumed to support a task because it supports chat. If a
provider is not configured for a task, the model reports
`provider_not_configured` and the UI shows an unavailable state.

## 5. Model discovery

`ModelHubService` (`backend/app/services/model_hub.py`) already discovers
audio pipeline tags from real Hub metadata: `automatic-speech-recognition`,
`text-to-speech`, `text-to-audio`, `audio-classification`, `audio-to-audio`,
`voice-activity-detection`, `audio-text-to-text`. Classification uses real
metadata (pipeline tag, library, licence, gated flag, parameter count,
provider mapping, revision SHA, files).

Labels: `HOSTED READY` (audio ASR only when the repo is in
`HF_AUDIO_ALLOWED_MODELS`, has a live provider, a supported licence and is not
gated), `LOCAL CANDIDATE` (plausible but not executable), `DISCOVERABLE`,
`GATED`, `UNSUPPORTED`, `UNKNOWN`. `LOCAL READY` is never awarded to audio in
this release. An audio repo never enters the text-chat selector.

The `/audio` catalogue (`AudioModelCatalogue`) links to discovery at
`/models?task=automatic-speech-recognition`.

## 6. Local audio runtime status

**Not supported in this release.** Transformers.js `^4.3.2` is present for
browser-local *text* models (`frontend/lib/local-inference/`). ASR/TTS
pipelines need separate workers, feature extractors and quantized ONNX
artifacts; the current text worker cannot run them. No local audio worker
ships, no model is auto-downloaded, and `LOCAL CANDIDATE` audio repos stay
discovery-only. The existing local Qwen and installed text models are
untouched.

## 7. Recording and microphone handling

`frontend/lib/audio-recorder.ts` (`WavRecorder`) and
`frontend/components/audio/AudioRecorder.tsx`:

- Permission is requested only on an explicit Record click (no load-time or
  background recording).
- Start, pause, resume, stop, discard and submit; recording indicator,
  elapsed clock and input-level meter.
- Output is a real 16-bit mono WAV encoded in the browser (no
  MediaRecorder format gamble).
- Nothing is transmitted until the user presses Transcribe.
- Permission-denied and no-device states are explained; upload remains
  available.
- Stop without submitting discards all samples.

## 8. Storage and privacy

Audio bytes are never persisted and never logged. There is **no audio
bucket**: the `generated-images` bucket is not used for audio, and no new
bucket is created (persistent audio was not implemented because the default
policy is no-retention; see §14).

Migration `backend/migrations/003_create_audio_transcriptions.sql` adds
`audio_transcriptions` (id, user_id FK → profiles ON DELETE CASCADE,
transcript text, model, provider, language, duration_ms, size_bytes,
created_at) plus owner-scoped RLS policies. A row is written only when a
signed-in user sends `persist=true` and persistence is configured. Account
export includes transcripts; account deletion cascades through the profile
FK. `GET`/`DELETE .../{id}` enforce ownership (404 for another user's row).

## 9. Voice chat integration

- Composer mic (`frontend/components/chat/Composer.tsx`): record or upload →
  transcribe with the selected hosted model → transcript is **inserted into
  the composer for review** → user sends it through the normal chat flow.
  Audio is never sent to a text-only model. Auto-send happens only when the
  user enables "Send transcript automatically" in Settings (default off).
- `/audio` "Use in chat" stores the reviewed draft in sessionStorage and
  opens `/chat` with it pre-filled.
- Read-aloud: `ChatMessage` speak button calls `POST /api/v1/audio/speech`
  via the separate TTS engine with the configured default speech model/voice
  (default off when no speech model is configured).
- Existing chat streaming, cancellation, history and manual model selection
  are unchanged. Model Intelligence still selects chat models only; it never
  receives audio.

## 10. Model orchestration integration

`AudioRouter.recommendations()` returns deterministic eligibility evidence
(configured vs unavailable, preference exclusions) with explicit limitations.
There is no measured accuracy, latency or quality dataset, so none is claimed
and no model is ranked by invented benchmarks. `local-only` excludes hosted
models (no local audio runtime) instead of substituting one. `privacy-first`
flags that hosted audio leaves the server. Preferences: execution (`balanced`,
`hosted`, `local-only`, `privacy-first`) and cost (`balanced`, `lowest`,
`fastest` — the last two only add a "no price/latency metadata" limitation).

## 11. Security controls

- Credentials server-side only; fixed provider hosts; no arbitrary URL fetch.
- Magic-byte + MIME-agreement validation; size/duration/sample-rate/channel caps.
- Dedicated rate buckets (`audio`, `speech`) plus per-user and global
  concurrency leases with renewal; upstream timeout `AUDIO_TIMEOUT_SECONDS`.
- Ownership checks on every transcript read/delete; RLS policies in migration 003.
- Errors sanitised (stable codes, no provider bodies, no audio/transcript logging).
- Speech responses `no-store` + `nosniff`; filenames normalised to `recording.<fmt>`.
- No recording without explicit user action; nothing retained by default.

## 12. Exact test results

Run 2026-12-14 on this machine (`.venv` Python 3.14.5, Node via npm):

| Suite | Result |
| --- | --- |
| Backend `pytest tests/` | **346 passed, 9 skipped, 0 failed** |
| Backend audio only (`tests/test_audio.py`) | 14 passed |
| Frontend `npm test` (Vitest) | **117 passed** (9 files) |
| Frontend `npm run lint` | clean |
| Frontend `npm run typecheck` | clean |
| Frontend `npm run build` | success (`/audio` route present) |

## 13. Real versus mocked verification

All automated provider calls use `httpx.MockTransport`; no paid inference was
made. **Not verified live:** any provider's real ASR/TTS response, Supabase
RLS/two-user isolation for transcripts, PostgreSQL execution of migration 003,
Docker startup, and real-browser microphone behaviour. Mocked tests prove
request shape, auth header, limits and error mapping — not provider uptime.

## 14. Remaining limitations

- No local/browser audio runtime; audio is hosted-only.
- No diarization (speaker segments) — no current adapter returns them.
- No audio classification / language-ID / VAD execution; discovery only.
- No persistent audio bucket or signed-URL playback of saved recordings
  (by design: no-retention default).
- Gemini ASR is not implemented (no documented unary ASR adapter used here).
- No measured accuracy/latency/quality benchmarks; recommendations are
  eligibility evidence only.
- Speech streaming and playback-speed control are not offered (the native
  `<audio controls>` player provides seek/pause/replay).
- Upload progress is indeterminate (no chunked upload); transcription is
  synchronous with a busy state.

## 15. Deployment and environment configuration

See `docs/DEPLOYMENT.md` ("Hosted audio") and `docs/PROVIDER_CONFIGURATION.md`
("Hosted audio"). New backend variables (all optional, defaults shown):
`AUDIO_ENABLED=true`, `AUDIO_MAX_UPLOAD_MB=25`, `AUDIO_MAX_DURATION_SECONDS=600`,
`AUDIO_TIMEOUT_SECONDS=120`, `AUDIO_RATE_LIMIT_PER_MINUTE=12`,
`AUDIO_SPEECH_RATE_LIMIT_PER_MINUTE=12`, `AUDIO_MAX_CONCURRENT_PER_USER=2`,
`AUDIO_GLOBAL_CONCURRENT=6`, `AUDIO_DEFAULT_TRANSCRIPTION_MODEL=groq/whisper-large-v3`,
`AUDIO_DEFAULT_SPEECH_MODEL=groq/canopylabs/orpheus-v1-english`,
`AUDIO_DEFAULT_VOICE=autumn`, `GROQ_ASR_MODEL`, `GROQ_TTS_MODEL`,
`XAI_STT_MODEL=grok-voice-transcribe-2.0`, `XAI_TTS_LANGUAGE=en`,
`GEMINI_TTS_MODEL=gemini-3.8-flash-tts`, `HF_AUDIO_ALLOWED_MODELS=`.
Apply migrations in order, including `003_create_audio_transcriptions.sql`.
Allow outbound HTTPS to `api.groq.com`, `api.x.ai`,
`generativelanguage.googleapis.com` and `router.huggingface.co` when the
matching provider is enabled.
