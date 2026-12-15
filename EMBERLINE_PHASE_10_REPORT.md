# EMBERLINE — PHASE 10 IMPLEMENTATION REPORT

Date: 2026-12-15. Baseline commit: `25c48aa` (`main`, clean working tree before changes). No commit, push or deployment was performed.

## SECTION A — Repository baseline

- Initial state: clean working tree at commit `25c48aad4eae1d68342082170f5731cab9e549ea` on `main`.
- Architecture inspected: Next.js/TypeScript frontend (App Router, `lib/api.ts` SSE client, `hooks/useChat.ts`, chat/audio/image/settings components, local Transformers.js inference) and FastAPI backend (provider adapters for Gemini/Groq/xAI/Hugging Face, capability `ModelRouter`, chat SSE route, document retrieval, audio domain/router, Cloudflare image provider, Supabase/PostgreSQL persistence, Phase 9 ASGI audio upload guard).
- Existing systems preserved: provider request formats and credentials, xAI model, Hugging Face discovery and hosted IDs, managed local `local:*` installs, document retrieval/RRF, audio endpoints and ownership, image generation, rate limits, ASGI upload guard, Phase 9 tests.
- Baseline frontend suite: 10 files, 124 tests passed. Baseline backend suite already passed before Phase 10 (379 passed/15 skipped without PostgreSQL); after adding Phase 10 changes the full existing suite remained green apart from intentional canonical-ID assertion updates.

## SECTION B — Phase 10.0: Model identity rebranding

Canonical identities and exact mappings:

| Public identity | Provider | Runtime | Actual underlying model | Legacy IDs kept resolving |
| --- | --- | --- | --- | --- |
| `dk_alpha` | Gemini | hosted | `settings.gemini_model` (default `gemini-3.8-flash`) | `gemini-3.8-flash` and configured value |
| `dk_beta` | Groq | hosted | `settings.groq_text_model` (default `openai/gpt-oss-120b`) | `groq-text` |
| `dk_gamma` | Groq | hosted | `settings.groq_vision_model` (default `qwen/qwen3.8-27b`, marked **Preview**) | `groq-vision` |
| `dk_delta` | Browser local | browser | `onnx-community/Qwen2.5-0.5B-Instruct` (Transformers.js) | `local:qwen2.5-0.5b-instruct` |

Registry implementation:

- Python source of truth: `backend/app/services/model_identity.py` with typed `CuratedModelIdentity`, `ModelCapabilitySet`, `resolve_identity_id`, `curated_identities_payload`, `feature_capabilities_payload`.
- TypeScript client mirror and runtime helpers: `frontend/lib/model-identity.ts`, `frontend/lib/runtime.ts`.
- `ModelRouter` exposes canonical IDs, keeps real provider/model IDs in `remote_id`, `provider_model_id`, `underlying_model`; rejects server-side `dk_delta` with `model_local_only`; includes `identities` and separate `feature_capabilities` in `/api/v1/models`.
- Discovery (Hugging Face `hf:*`) and locally installed models (`local:*`) retain their own IDs and are marked non-curated; xAI remains unchanged (unknown custom xAI model IDs fail closed for optional capability claims).
- Configured model IDs are tied to known capability profiles. Unknown custom hosted model IDs fail closed as text-only with a 32k context and 4k output limit. Groq's Qwen 3.8 27B carries `preview: true` in the model and identity payloads and the selector shows it.
- Frontend selector uses `dk_*` labels with concise metadata; provider/model details remain visible in tooltips/message diagnostics. `dk_delta` is appended as the built-in local model and resolves to the existing local Qwen runtime.
- Backward compatibility: stored legacy IDs resolve in the backend router and in frontend `restoreModelId`; historical messages display canonical or original unknown IDs gracefully. No database migration was added.

## SECTION C — Phase 10.1: Unified multimodal runtime

- `backend/app/runtime/contracts.py`: typed `ContentPart` (text, image, document, raw audio, audio transcript, document context), `RuntimeRequest`, `RuntimeResponse`, `RuntimeDiagnostics`, normalized `ErrorCategory`, and safe diagnostics serialization.
- `backend/app/runtime/capabilities.py`: hard capability checks (`ModelRuntimeCapabilities`, `required_modalities`, `validate_execution`) reject vision on text-only models, document context on local models, raw audio on chat models, image/audio output on chat models, invalid attachments, oversized text/image content, and server execution of local models before provider calls.
- `backend/app/runtime/adapters.py`: thin adapters delegate to existing provider implementations: `prepare_chat` + `TextGenerationAdapter`/`VisionAdapter` for chat/vision, `AudioAdapter` for the existing audio router, `ImageGenerationAdapter` for Cloudflare image generation (requires explicit user initiation). Multi-step plan metadata is produced for document, image, and generation steps.
- Text/chat: `POST /api/v1/chat/stream` uses `prepare_chat`; preserves message format, SSE events, context plan, persistence, cancellation, retries and error shape, and adds safe diagnostics fields (`identity`, `provider_model`, `task`, input modalities, output modality, resolution source, plan, duration, retry/cancellation status, error category).
- Vision: image attachments still flow through existing provider adapters; capability rejection occurs before provider call; composer no longer silently switches to a vision model and instead shows the incompatibility plus an explicit switch button. Image bytes are not forwarded to the local model.
- Documents: existing extraction, chunking, ownership checks, hybrid retrieval, source references and empty/error handling are preserved. Document context requires a model with `document_context`; local models are filtered out of document tasks.
- Audio: existing ASGI upload guard, validation, transcription, explicit transcript handoff, optional history, speech and ownership are preserved. Groq TTS audit fixes: safe upstream error code extraction and logging (no message/body/secrets), distinct 400/403/404/429/5xx mapping, WAV header validation rejecting non-WAV bodies, and CORS exposure of `X-Audio-Model`, `X-Audio-Provider`, `X-Audio-Duration-Ms` plus `X-Request-ID`. The production Groq TTS failure could not be reproduced live without a paid request; mocked tests verify the documented request payload and these failure paths.
- Image generation: remains Cloudflare FLUX in Image Studio, user-initiated only, routed through `ImageGenerationAdapter`; image understanding and image generation capabilities are separate.
- Local inference: `dk_delta` maps to the verified browser-local Qwen2.5 0.5B runtime, stays out of the backend executable list, respects installation/runtime state, supports cancellation/loading errors, and never silently falls back to a hosted provider.

## SECTION D — Phase 10.2: Advanced orchestration

- Task classification extended in `backend/app/services/task_classification.py` with translation, document Q&A, document summarisation, audio transcription and speech generation, keeping existing categories/types. Frontend `lib/orchestration.ts` adds matching task options and transparent prompt suggestions.
- Capability compatibility is a hard filter before suitability scoring: vision task excludes non-vision models, document tasks exclude models without document context (including local), audio tasks exclude all chat models and point to the Audio workspace, image generation points to Image Studio, unavailable/uninstalled/context-too-small models are excluded.
- Recommendations distinguish curated (`dk_*`), discovered hosted (`hf:*`), and browser-local models; explanations disclose required capabilities and limitations; recommendations make no provider calls.
- Manual selection always wins. Automatic selection remains opt-in; when it selects a model, the chosen ID is passed as an explicit override to `useChat.send` so that request executes with the selected model. Automatic selection still never changes local → hosted or mid-stream.
- Fallback is explicit opt-in and now restricted to transient provider errors (`provider_timeout`, `hf_timeout`, `provider_rate_limited`, `provider_unavailable`, `hf_stream_interrupted`); authentication failures, capability mismatches and bad requests never switch provider. Local models never fall back to hosted models.
- Streaming preserves SSE events and adds normalized diagnostics; incomplete streams remain structured errors. Cancellation preserves stop signals, upstream close, lease cleanup and honest cancelled status without claiming remote provider termination.
- Usage/billing attribution is preserved; diagnostics include no secrets, credentials or user content.

## SECTION E2 — Pre-commit audit corrections

- Capability metadata now follows the configured model ID. Unknown custom `XAI_MODEL`, `GEMINI_MODEL`, `GROQ_TEXT_MODEL` or `GROQ_VISION_MODEL` values fail closed for optional capabilities, and identity payloads use the same effective capabilities.
- Groq `qwen/qwen3.8-27b` is explicitly marked Preview (`preview: true`) in backend model/identity payloads and the typed frontend mirror/selector.
- Runtime image validation now includes actual image content parts, so unsupported image types (for example GIF to the Groq vision slot) are rejected before any provider call.
- Generic provider fallback now excludes paid (`free_tier` false) candidates unless a separate explicit paid-consent flag is supplied; the route never supplies that flag. Frontend fallback defaults off. Fallback diagnostics now report the candidate provider's real `provider_model` after a switch.
- Manual model selection always blocks automatic selection. Automatic override IDs are passed to the exchange callback so guest conversation history records the model that actually ran.
- Groq TTS rejects non-WAV output formats before network access and validates both the RIFF/RF64 marker and the WAVE form marker.
- Legacy restore now also uses `legacy_ids` from the backend catalogue, so a stored custom `GEMINI_MODEL` value resolves to `dk_alpha` when that model is configured.

## SECTION E — Phase 10.3: Integration, testing, security, reliability

- Security: no API keys exposed in catalogue/identity payloads; upstream audio errors log only sanitized machine codes; image/audio validation and size limits remain; Phase 9 ASGI upload guard untouched; ownership checks for documents, conversations, audio history and images preserved; local model cannot be invoked as a server provider; no new outbound URLs from untrusted metadata; no database migrations or production data changes.
- Database: no schema or migration changes; Phase 10 is additive metadata and alias resolution.
- Performance: no new background model calls, no provider calls during recommendations, existing concurrency leases and size limits preserved; runtime checks are constant-time metadata validation.
- Documentation: this report plus updates to `README.md`, `docs/ARCHITECTURE.md`, `docs/PROVIDER_CONFIGURATION.md`.

## SECTION F — File inventory

Added:

- `backend/app/services/model_identity.py` — canonical curated identity registry and payloads.
- `backend/app/runtime/__init__.py`, `contracts.py`, `capabilities.py`, `adapters.py` — unified runtime contracts, validation, diagnostics, adapters.
- `frontend/lib/model-identity.ts`, `frontend/lib/runtime.ts` — frontend identity mirror and runtime/error helpers.
- `backend/tests/test_model_identity.py`, `test_runtime_contract.py`, `test_phase10_audio.py` — Phase 10 identity, runtime and Groq TTS regression tests.
- `frontend/tests/phase10-runtime.test.ts` — identity, local `dk_delta`, orchestration filters, error normalization, auto-selection override and local image rejection tests.
- `EMBERLINE_PHASE_10_REPORT.md` — this report.

Modified:

- `backend/app/providers/base.py` — explicit capability fields/modalities and identity metadata on model records.
- `backend/app/providers/router.py` — canonical IDs, alias resolution, local-only rejection, identity/feature payloads, improved fallback exclusion.
- `backend/app/services/task_classification.py` — new task types and modality-aware classification.
- `backend/app/api/routes/chat.py` — runtime preparation, capability checks, diagnostics, transient-only fallback.
- `backend/app/api/routes/images.py` — route image generation through runtime adapter (explicit user initiation).
- `backend/app/audio/providers/base.py`, `groq.py` — safe upstream error code logging/mapping and WAV validation.
- `backend/app/main.py` — expose audio diagnostic headers via CORS.
- `backend/tests/test_health.py`, `test_router.py`, `test_provider_routing.py`, `test_huggingface.py` — update legacy public-ID assertions to canonical IDs and add alias resolution assertion.
- `frontend/lib/types.ts`, `api.ts`, `models.ts` — identity/capability types, stream diagnostics, concise curated labels/provider details.
- `frontend/lib/local-inference/model-config.ts`, `inventory.ts` — `dk_delta` mapping, alias-aware restore (including backend-provided legacy IDs), local spec resolution.
- `frontend/lib/orchestration.ts` — new tasks, hard capability filters, source distinction, local identification.
- `frontend/hooks/useChat.ts` — model override execution, local image guard, diagnostics on messages.
- `frontend/components/chat/Composer.tsx` — explicit image incompatibility notice and switch action, curated option labels, no silent model switching.
- `frontend/components/chat/ChatWorkspace.tsx` — `dk_delta` catalogue entry and effective model override for auto-selection.
- `frontend/components/chat/ChatMessage.tsx` — canonical model display and provider-model diagnostic title.
- `frontend/components/settings/SettingsPanel.tsx` — use `dk_delta` in model list.
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROVIDER_CONFIGURATION.md` — Phase 10 documentation updates.

Deleted: none.

## SECTION G — Test results

Commands executed (final results recorded after the last fix):

- Backend: `cd backend && python -m pytest -o addopts="" -q -ra` — **418 passed, 15 skipped** (baseline after Phase 9: 379 passed, 15 skipped; +39 Phase 10 tests including audit regressions). The project `pytest.ini` suppresses the summary line, so counts were read with `addopts` cleared; the same suite passed with the normal command.
- Frontend: `cd frontend && npx vitest run && npm run lint && npm run typecheck && npm run build` — **11 files, 136 tests passed** (baseline: 10 files, 124 tests; +12 Phase 10 tests); ESLint clean; TypeScript clean; Next.js production build succeeded.
- Backend skips: 1 Tesseract binary missing (`test_ocr.py:79`), 6 PostgreSQL audio (`TEST_DATABASE_URL` not set), 6 PostgreSQL JSONB (`TEST_DATABASE_URL` not set), 2 PostgreSQL vector (isolated PostgreSQL binaries unavailable). No Phase 10 tests were skipped.
- PostgreSQL integration tests were not run locally because no PostgreSQL test instance is available in this environment; they remain in the existing CI jobs (`postgres-jsonb`, `postgres-audio`).
- Docker build was not available/run in this local Windows environment; CI `docker` job unchanged. No deployment was performed.

## SECTION H — Known limitations

- Live hosted inference was not verified for any provider; all Phase 10 provider checks are mocked. The production Groq TTS failure cause is still unconfirmed without live provider logs or a paid call; the code now exposes safe upstream codes and validates WAV responses.
- `dk_delta` requires browser WebGPU/WASM and downloads about 400 MB on first use; it is text-only and cannot process images or document context.
- Audio and image generation are separate workspaces, not chat-selectable model capabilities; audio tasks intentionally have no chat model recommendation.
- Streaming diagnostics/event normalization is additive to existing SSE events; full provider-native request cancellation confirmation is not claimed.
- Production text/vision chat uses `prepare_chat` capability validation and then the existing provider stream path directly. `TextGenerationAdapter` and `VisionAdapter` are thin tested helpers, not separate production execution paths; `AudioAdapter` is likewise not wired into the deliberately separate audio routes. `ImageGenerationAdapter` is used by the image route.
- xAI and discovered Hugging Face models keep their own IDs (not `dk_*` curated identities) by design.
- Live PostgreSQL tests, Docker build and deployment checks were not executed locally.

## SECTION I — Final phase status

- Phase 10.0 — COMPLETE (identity registry, mappings, UI branding, legacy compatibility, separation of discovered/installed models).
- Phase 10.1 — COMPLETE for text, vision, documents, image generation and local integration; audio TTS code defects fixed with mocked regression tests and pre-commit audit corrections, but live Groq TTS verification remains unconfirmed (documented limitation).
- Phase 10.2 — COMPLETE (task classification, hard capability filtering, recommendations, controlled auto-selection execution fix, transient-only explicit fallback, diagnostics, cancellation preservation).
- Phase 10.3 — COMPLETE for local verification (tests, static checks, production frontend build, security review, docs); PostgreSQL integration and Docker build were not run locally (CI infrastructure available).
- Overall Phase 10 — COMPLETE with documented verification limitations: no live provider, PostgreSQL integration or Docker/deployment verification was performed locally; mocked tests do not establish live provider success.
