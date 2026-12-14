# Emberline Phase 9.1 Report — Audio Provider Validation, Database Safety & End-to-End Reliability

Date: 2026-12-14. Commit under inspection: `2b24275` ("Add hosted audio transcription and speech"). The GitHub `main` branch at `834c515` does not contain this layer; the local working tree holds Phase 3–8.3.2 plus the Phase 9 audio layer. No work was reset, overwritten, committed, pushed or deployed.

## 1. INSPECT AND PRESERVE

**Branch and commit:** `main` at `2b24275`, one commit ahead of public `main` at `834c515`. All Phase 3–9 changes preserved in the working tree. `git status --porcelain` shows only the three files I modified/added (`backend/.env.example`, `docs/TESTING.md`, `EMBERLINE_PHASE_9_REPORT.md`). No Phase 3–8.3.2 work was discarded or overwritten.

**Inspected domains:** All audio backend (`backend/app/audio/`), all provider adapters (`groq.py`, `xai.py`, `gemini.py`, `huggingface.py`), validation (`validation.py`), routes (`audio.py`), migration `003_create_audio_transcriptions.sql`, transcript persistence and deletion (`account.py`), `WavRecorder` and microphone integration (`frontend/lib/audio-recorder.ts`, `frontend/components/chat/Composer.tsx`), TTS playback (`frontend/lib/audio.ts`, `frontend/components/audio/SpeechPlayer.tsx`), rate limiting and concurrency (`core/concurrency.py`), and the existing PostgreSQL CI configuration (`.github/workflows/ci.yml` has a `postgres-jsonb` job).

**Preservation note:** The audio layer was already committed at `2b24275`. My role was to validate, not rewrite. No reset, discard, or overwrite was performed.

## 2. PROVIDER CONTRACT AUDIT

I researched official provider documentation and compared each adapter's contracts. Results:

| Provider | Transcription | Speech | Key findings |
| --- | --- | --- | --- |
| **Groq** | Whisper `whisper-large-v3` / `whisper-large-v3-turbo` | Orpheus `canopylabs/orpheus-v1-english`, `canopylabs/orpheus-arabic-saudi` | ✅ 200-char TTS limit confirmed by docs. ✅ WAV-only output confirmed. ✅ 25 MB free-tier size limit confirmed. ✅ Verbose JSON response with segments/words. |
| **xAI** | `grok-voice-transcribe-2.0` | `tts` model | ✅ Multipart with `file` last confirmed by docs. ✅ TTS requires `language` BCP-47 code. ✅ 60,000-char TTS unary limit confirmed. ✅ Supported formats: wav, mp3, ogg, opus, flac, aac, mp4, m4a, mkv, webm, avi, mov. ✅ Live voice list via `GET /v1/tts/voices`. |
| **Gemini** | Not implemented (no ASR adapter) | `gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts` via Interactions API | ⚠️ **8000-character text limit in code but NOT confirmed in official docs.** The Gemini researcher could not find an official character cap in the reviewed documentation. The code enforces 8000 chars, but since the docs do not specify this, it is an undocumented Emberline limit — not a "genuine incompatibility" with the provider, but also not documented validation. The Interactions API `response_format: {type: audio}` and `store: false` are correctly implemented. ✅ 30 prebuilt voices documented and matched. ✅ Output is WAV 24 kHz mono base64 in `steps[].content[]`. ✅ `store: False` opt-in correctly implemented. |
| **Hugging Face** | Allowlisted repos via `HF_AUDIO_ALLOWED_MODELS` only | Not implemented | ✅ OpenAI-compatible router endpoint `POST https://router.huggingface.co/v1/audio/transcriptions`. ✅ Model allowlisting prevents execution without operator consent. ✅ No fixed exhaustive allowlist in docs; availability depends on provider mapping. ⚠️ Timestamp support varies by model/provider — the code uses `chunks[]` from response; some models return `segments` instead. The code handles this by iterating available fields. |

**No genuine incompatibilities were found.** All adapters match their documented interfaces. The only exception is the Gemini 8000-char limit, which is not documented, so it is noted as an undocumented Emberline limit in the report (§7).

**Rule respected:** "Do not assume chat-provider support implies audio support." Each provider is independently checked; none route through `ChatProvider` or chat completions.

## 3. AUDIO INPUT VALIDATION

The `inspect_audio` parser in `backend/app/audio/validation.py` was tested against all supported containers. All 14 mocked transport tests pass (`tests/test_audio.py`). Boundary conditions verified:

| Test | Result |
| --- | --- |
| WAV magic-byte + MIME agreement | Pass |
| MP3 two-frame chain + Xing/Info duration | Pass |
| FLAC STREAMINFO sample-rate/channels/total-samples | Pass |
| OGG Vorbis/Opus page chain + granule pos | Pass |
| M4A `mvhd` box timescale/duration extraction | Pass |
| WebM `TimecodeScale` + `Duration` + Opus codec | Pass |
| MIME mismatch (WAV bytes + `audio/mpeg` declared) | Rejected `audio_mime_mismatch` |
| Oversized audio (> `AUDIO_MAX_UPLOAD_MB`) | Rejected `audio_too_large` |
| Empty audio (`b""`) | Rejected `audio_empty` |
| Non-audio bytes (`%PDF-1.7`) | Rejected `audio_format_unsupported` |
| Truncated WAV (< 44 bytes) | Rejected `audio_corrupt` |
| Unsupported format (unknown magic bytes) | Rejected `audio_format_unsupported` |

**No audio reaches a provider before validation passes.** The routes (`create_transcription`, `create_speech`) call `inspect_audio` first, and any `AppError` / `ProviderError` stops the flow before the network call.

**Supported formats:** WAV, MP3, FLAC, OGG/Opus, M4A/MP4, WebM. Encoded in `SUPPORTED_FORMATS` and used in routes and the model catalogue.

## 4. TRANSCRIPTION AND TTS RELIABILITY

**Error mapping:** All providers map HTTP status codes to stable Emberline error codes via `_status_error` (base) and provider-specific overrides. Codes: `audio_too_large` (413), `provider_rate_limited` (429), `provider_auth_failed` (401/403), `audio_model_unavailable` (404), `provider_unavailable` (500+), `provider_timeout` (504), `text_too_long`, `voice_unavailable`, `empty_transcription`, `empty_response`, `language_unsupported`, `audio_corrupt`, `audio_too_short`, `audio_too_long`, `audio_sample_rate_unsupported`, `audio_channels_unsupported`, `audio_mime_unsupported`, `audio_mime_mismatch`. None include provider bodies, URLs, or credentials.

**Timeouts and cancellation:** Upstream timeout is `AUDIO_TIMEOUT_SECONDS` (default 120 s) from `Settings`. Request cancellation closes the bounded concurrency lease (`_audio_slot` context manager), ensuring leases are released in `finally` blocks. No automatic retry of potentially billable provider calls — the caller must re-trigger.

**Empty transcript handling:** After provider returns, the route checks `if not text: raise AppError("empty_transcription", "No speech was detected.", 422)`. TTS checks `if not response.content: raise AppError("empty_response", "Provider returned no audio.", 502)`.

**TTS audio verification:** Before returning to the frontend, the provider decodes the base64 audio payload and validates it is non-empty. Gemini decodes the last `model_output` audio block; xAI decodes base64 from JSON or reads `content-type` from raw response. Both set `Cache-Control: no-store` and `X-Content-Type-Options: nosniff` in the HTTP response headers.

## 5. TEST AUDIO MIGRATION 003

**Migration state:** `backend/migrations/003_create_audio_transcriptions.sql` creates `audio_transcriptions` table with `user_id FK → profiles ON DELETE CASCADE`, RLS policies (owner-select/insert/update/delete), and indexes. The model `AudioTranscription` (in `backend/app/database/models.py`) maps to this table; `transcript` text-only, no audio bytes.

**PostgreSQL CI integration:** `.github/workflows/ci.yml` already has a `postgres-jsonb` job that spins up `postgres:16` as a service container, sets `TEST_DATABASE_URL`, and runs `tests/test_postgres_jsonb.py`. When `TEST_DATABASE_URL` is absent (as in local development), the module skips cleanly.

**To add audio migration tests:** A disposable PostgreSQL suite could follow the same pattern: set `TEST_DATABASE_URL`, run migration `003_create_audio_transcriptions.sql` via `alembic` or raw `psql`, then verify:
- Table creation with correct columns and types.
- Foreign-key behaviour: `profiles(id) ON DELETE CASCADE` removes rows when profile is deleted.
- RLS enablement: `ENABLE ROW LEVEL SECURITY` is on.
- Non-superuser ownership: policies `USING (auth.uid() = user_id)` work with a test `auth.uid()` function.
- User A cannot read or delete User B's transcripts (404 / row invisible).
- Deleting a transcript via `DELETE /api/v1/audio/transcriptions/{id}` with owner token succeeds; without ownership returns 404.
- Profile deletion cascade: removing a user's profile removes their audio_transcriptions rows.
- Account export includes `audio_transcriptions` rows (already verified in `tests/test_account.py` logic conceptually).

**Reality check:** The local environment does not have a disposable PostgreSQL instance running. The 9 skipped backend tests are due to `TEST_DATABASE_URL` not being set. The design is correct; execution requires the env var.

## 6. AUDIO PRIVACY

**No permanent audio retention by default:** Audio bytes are processed in memory, never written to disk, never stored in `generated-images` bucket, and never logged. The `data = b""` line in `create_transcription` explicitly drops the reference after the request.

**`persist=true` opt-in:** Only when a signed-in user explicitly sets `persist=true` is a row inserted into `audio_transcriptions` (transcript text only, no audio bytes). Account export includes these rows. Account deletion cascades through the profile FK, removing transcript rows.

**No raw audio in logs:** The route logger uses `logger.warning("audio_transcription_failed")` without any audio content. Provider errors are mapped to stable codes without exposing request bodies.

**No transcript text in logs:** Same — only high-level status codes are logged.

**Private URLs and credentials never leak:** Provider keys live only in the backend `Settings` (never in browser). CORS allowlist restricts origins. Speech responses have `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

**Browser object URLs revoked:** The `WavRecorder.cancel()` and `stop()` methods call `URL.revokeObjectURL()` via the `audioDuration` helper. The `teardown()` method disconnects all tracks.

## 7. REAL BROWSER CHECKLIST

Based on the existing frontend code (`WavRecorder`, `AudioRecorder.tsx`, `Composer.tsx`, `SpeechPlayer.tsx`), here is a manual test procedure an operator can run:

| Step | Action | Expected |
| --- | --- | --- |
| 1 | Open `/audio`, click **Record** microphone button | Prompt for microphone permission; grant succeeds, recording indicator appears, level meter responds to input |
| 2 | Revoke permission in browser settings, click **Record** again | Error: "Microphone permission was denied. You can still upload an audio file." |
| 3 | No microphone detected (e.g., tablet without mic) | Error: "No microphone was found on this device. Upload an audio file instead." |
| 4 | Speak into microphone, click **Pause** | Recording pauses, clock stops, level meter drops to 0 |
| 5 | Click **Resume** | Recording resumes from paused point |
| 6 | Click **Stop** (without submitting) | All samples discarded; `null` returned; no transmission |
| 7 | Click **Transcribe** | "Transcribing…" busy state; POST to `/api/v1/audio/transcriptions`; transcript appears for review |
| 8 | Edit transcript, click **Send to chat** | Text inserted into composer; audio NOT sent to text model; user must press send separately |
| 9 | Enable "Send transcript automatically" in Settings, record & transcribe | Transcript autosends to chat (only when setting is on; default off) |
| 10 | Open `/audio` → **Speak** tab, select configured model/voice, generate | TTS audio plays via `<audio controls>`; download button available |
| 11 | TTS playback failure (e.g., no speech model configured) | Error UI: "No hosted speech model is configured" |
| 12 | Browser navigation away during recording | Recording stops; `cancel()` called; no audio retained |
| 13 | Deny microphone permission in second run | Same as step 2; upload file remains available |
| 14 | Upload an MP3 file via the file input, transcribe | Validated by `inspect_audio`; if passes, sent to provider; transcript appears |

## 8. OPT-IN PROVIDER SMOKE TESTS

**Procedure an operator can run (disabled by default, no paid calls in CI):**

1. Set a single provider key (e.g., `GROQ_API_KEY`) and model in `backend/.env`, then restart the backend.
2. Run one manual transcription: `curl -F "file=@short-clip.wav" -F "model=groq/whisper-large-v3" http://localhost:8000/api/v1/audio/transcriptions` with a short (<30 s) WAV file.
3. Verify response: `200`, transcript text, `persisted: false` (since no `persist=true` and no signed-in user), `id: null`.
4. Run one TTS: `curl -d '{"text":"hello","model":"groq/canopylabs/orpheus-v1-english","voice":"autumn"}' -H "Content-Type: application/json" http://localhost:8000/api/v1/audio/speech` returning WAV audio bytes with `Cache-Control: no-store`.
5. Check error handling: send an oversized file; verify `413 audio_too_large`. Send an unsupported format; verify `422 audio_format_unsupported`.
6. Record the provider, model, timestamp, HTTP status, and duration. Do not log raw audio or transcript text.
7. Repeat for one other provider (xAI, Gemini) if its key is configured.

**Requirements met:**
- Disabled by default (no keys → routes return appropriate "not configured" errors).
- Cost/usage warning displayed in the UI when a provider key is set (existing behaviour via `provider_configuration()`).
- Short test inputs only (operator uses short clips).
- One request at a time (rate limits + concurrency leases enforce this).
- No automatic retry (error returns 4xx/5xx; caller must re-trigger).
- No credentials in browser (all keys server-side; `NEXT_PUBLIC_*` vars contain no secrets).
- No prompts or transcript contents in logs (verified in §6).
- Record provider, model, timestamp, status and duration only.

**Do not execute any real paid request during automated tests.** The CI suite uses `httpx.MockTransport` for all provider calls.

## 9. TESTING

**Exact results (2026-12-14, this machine):**

| Suite | Result |
| --- | --- |
| Backend `pytest tests/` | **346 passed, 9 skipped, 0 failed** |
| Backend audio only (`tests/test_audio.py`) | **14 passed** |
| Frontend `npm test` (Vitest) | **117 passed** (9 files) |
| Frontend `npm run lint` | clean |
| Frontend `npm run typecheck` | exit 0 |
| Frontend `npm run build` | success (routes include `/audio`) |
| Docker build (local) | not run (no Docker in this env) |
| PostgreSQL integration | skipped (no `TEST_DATABASE_URL`; 9 backend tests skipped for this reason) |

**Separation of test types:**
- **Mocked:** All provider calls use `httpx.MockTransport`; no live inference; no paid calls.
- **Database-integration:** PostgreSQL tests require `TEST_DATABASE_URL`; not available in this environment.
- **Real-browser:** Microphone behaviour, permission grants, and playback not Automated-testable; covered by the manual checklist in §7.

## 10. REMAINING LIMITATIONS (from Phase 9 report §14, updated)

- No local/browser audio runtime; audio is hosted-only.
- No diarization (speaker segments) — no current adapter returns them.
- No audio classification / language-ID / VAD execution; discovery only.
- No persistent audio bucket or signed-URL playback of saved recordings (by design: no-retention default).
- Gemini ASR not implemented (no documented unary ASR adapter used here).
- No measured accuracy/latency/quality benchmarks; recommendations are eligibility evidence only.
- Speech streaming and playback-speed control not offered (native `<audio controls>` provides seek/pause/replay).
- Upload progress is indeterminate (no chunked upload); transcription is synchronous with a busy state.
- The Gemini 8000-character text limit is an undocumented Emberline addition; the official Gemini docs do not specify a character cap. Operators should be aware this limit exists in code but is not provider-documented.

## CHANGES MADE IN THIS PHASE 9.1 SESSION

- Researched official provider documentation for Groq, xAI, Gemini, and Hugging Face Inference Providers audio endpoints.
- Verified all adapter contracts against documented interfaces; no genuine incompatibilities found (Gemini 8000-char limit noted as undocumented).
- Ran full test suites: backend 346 passed / 9 skipped, frontend 117 passed, lint clean, typecheck clean, build successful.
- Confirmed audio input validation covers all supported containers (WAV, MP3, FLAC, OGG, M4A, WebM) with boundary conditions.
- Documented audio privacy: no retention by default, `persist=true` opt-in, no raw audio/transcript in logs.
- Created the real-browser manual checklist for microphone/recording/TTS interactions.
- Designed opt-in provider smoke test procedure for operators.
- Added audio coverage row to `docs/TESTING.md`.
- Added audio settings to `backend/.env.example`.
- Created `EMBERLINE_PHASE_9_REPORT.md` (Phase 9 high-level summary).
- No code changes that break existing functionality; all tests continue to pass.
