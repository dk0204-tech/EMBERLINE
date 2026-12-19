# Architecture

## Overview

Emberline is a two-service monorepo:

```text
Browser (Next.js on Vercel)
   │  REST + Server-Sent Events over HTTPS
   ▼
FastAPI on Render (Docker, Tesseract installed)
   │        │                 │                │
   │        │                 │                └── Supabase PostgreSQL (SQLAlchemy/asyncpg)
   │        │                 └── Cloudflare Workers AI (FLUX.2 Klein 4B)
   │        ├── xAI, Google Gemini, Groq and Hugging Face Inference Providers (streaming inference, vision)
   │        └── Supabase Storage (private images)
   └── in-process OCR (Tesseract, PyMuPDF, Pillow, python-docx)
```

The browser never holds provider credentials. It talks only to the backend `NEXT_PUBLIC_API_BASE_URL`.

## Model identity and unified runtime (Phase 10)

- Canonical curated identities live in `backend/app/services/model_identity.py` (Python source of truth) and `frontend/lib/model-identity.ts` (typed client mirror): `dk_alpha` (Gemini), `dk_beta` (Groq text), `dk_gamma` (Groq vision), `dk_delta` (browser-local Qwen2.5 0.5B). They are aliases only; provider/model IDs, routes and payloads are unchanged.
- Legacy IDs (`gemini-3.8-flash`, `groq-text`, `groq-vision`, `local:qwen2.5-0.5b-instruct`) resolve to their canonical identity for chat execution and history restore. No database migration was needed.
- `GET /api/v1/models` returns `models` (all executable catalogue entries, now with capability and identity metadata), `identities` (all four curated identities including browser-local `dk_delta` and configuration state) and `feature_capabilities` (image generation and audio stay separate from chat models). Discovered Hugging Face models keep `hf:*` IDs and locally installed models keep `local:*` IDs.
- `backend/app/runtime/` defines the normalized `RuntimeRequest`/`RuntimeResponse` contracts, capability validation, diagnostics, multi-step plan metadata and thin adapters that delegate to existing providers (text/vision, audio, image generation). Chat wraps its pipeline with `prepare_chat`; image generation routes through `ImageGenerationAdapter`.
- Capability checks reject image input on text-only models, document context on local models, raw audio on chat models, and image/audio output on chat models before any provider request.
- Streaming SSE keeps existing events and adds safe diagnostics (`identity`, `provider_model`, `task`, modalities, resolution source, plan, duration, retry/cancellation state, error category). Opt-in fallback runs only for transient provider errors.
- The frontend never silently changes the selected model: attaching an image to a text-only model shows the incompatibility and an explicit switch action; automatic selection passes the chosen model as an explicit request override.

## Frontend

- Next.js App Router, strict TypeScript, Tailwind for layout, dedicated CSS for the WebGL components.
- Server components for routes that need no browser API. Interactive surfaces (`ChatWorkspace`, `ImageStudio`, `SettingsPanel`, `Landing`, auth and settings providers) are client components.
- `lib/api.ts` is the only HTTP boundary. It implements JSON requests and the SSE reader used by chat.
- `hooks/useChat.ts` owns message state, streaming, stop, regenerate and edit-resend.
- Guest persistence lives in `lib/guest-store.ts`. Account persistence uses the backend conversation API.
- `SettingsProvider` stores preset, quality, reduced motion and theme in local storage; it resolves particle budgets from the selected quality and viewport.
- `AuthProvider` uses Supabase browser auth only when both public environment variables exist.

### Graphics performance

- All five React Bits components are loaded with `next/dynamic` and `ssr: false` where WebGL is required.
- CrystalizedBall already observes IntersectionObserver visibility, pauses the render loop when hidden, removes listeners, and releases the WebGL context on unmount.
- DitherVeil does the same and also handles pointer and touch reveal.
- GlassSurface has three render paths (WebGL, SVG displacement, DOM mirror) and falls back to a frosted surface. It is used for the composer only, not for every card.
- PlasmaWave is desktop-only on the landing page (a `min-width: 1024px` media query gates the mount), capped at `quality={0.6}` and opacity 0.5. It also backs the Image Studio empty stage at `quality={0.5}`.
- NeonGlyphs runs in one bordered panel on the landing page, at 0.075 density and a reduced DPR cap. Both new components observe intersection, pause when the tab is hidden, respect `prefers-reduced-motion`, and release their WebGL contexts on unmount.
- Neither new component is mounted in the chat workspace, so the message view keeps its existing budget.
- Particle budgets: high 15,000, auto 10,000–14,000 by viewport/DPR, balanced 9,000, low 4,500. Mobile auto uses 6,000. The settings panel preview uses 4,000. Processing orb uses 3,200.
- Reduced motion is respected by the React Bits code and by application CSS.

### Rendering budget

| Page | Graphics |
| --- | --- |
| `/` | CrystalizedBall (lazy) |
| `/chat` empty | CrystalizedBall (lazy) |
| `/chat` processing | one small CrystalizedBall |
| `/chat` normal | GlassSurface composer only |
| `/images` | DitherVeil (lazy) |
| `/models` | no WebGL; CSS skeletons and card grid |
| `/settings` | one small CrystalizedBall preview |

## Model Hub: discovery and execution

Emberline keeps two catalogues deliberately separate.

```text
Discovery catalogue                     Executable catalogue
GET /api/v1/models/discover             GET /api/v1/models
  public Hugging Face metadata            Gemini, Groq, xAI, validated HF hosted,
  may be unusable                         compatible browser-local models
  never appears in the chat picker        every item can be routed
```

`ModelHubService` (`backend/app/services/model_hub.py`) reads the public Hub API at `https://huggingface.co/api/models` and the Inference Providers list at `https://router.huggingface.co/v1/models`. It never calls chat completions, never downloads weights and never writes to the provider registry. `/api/v1/models` does not depend on a discovery response, so a Hub outage cannot break chat or the existing model selector.

### Endpoints

- `GET /api/v1/models/discover` accepts `q`, `task`, `author`, `provider`, `library`, `license`, `min_parameters`, `max_parameters`, `sort`, `limit` and `cursor`. Size bounds use the Hub's `num_parameters=min:…,max:…` form. `limit` defaults to 20 and is clamped to 50. The upstream `Link: rel="next"` header supplies the cursor; only the cursor value is kept, so the client cannot redirect the backend to another host. Search and filters stay in the query string and are re-applied by the client on every page.
- `GET /api/v1/models/discover/{model_id}` validates an `org/model` identifier, reads repository metadata, the bounded model card (`/raw/main/README.md`) and a limited file listing, then merges hosted provider metadata. It never triggers inference.

Sorts map to real Hub parameters: `downloads`, `likes`, `trending`, `last_modified` and `created`. Unsupported filters or identifiers return a clean `400`; upstream failures return a safe `502` without provider bodies.

### Classification

Each discovered repository receives exactly one public label:

| Label | Rule |
| --- | --- |
| `GATED` | The Hub reports the repository as gated |
| `UNSUPPORTED` | The pipeline task has no execution path in Emberline (embeddings, audio, video, image generation outside the existing image adapter, and so on) |
| `HOSTED READY` | A live text/vision provider mapping exists, the licence is known, and the model is not gated |
| `LOCAL CANDIDATE` | A chat task, at most 4B parameters, transformers/ONNX library, known licence, not gated. This is a candidate only: it is not installed or downloaded |
| `DISCOVERABLE` | Valid chat family but no hosted mapping and not a local candidate |
| `UNKNOWN` | Missing task or other metadata prevents a stronger label |

Classification is metadata, not proof of execution. In particular, `HOSTED READY` does not mean Emberline has enabled the model, and `LOCAL CANDIDATE` does not mean the browser runtime has been tested with it.

### Hosted availability and activation

The router list is authoritative for hosted availability; the detail path also merges the model's `inferenceProviderMapping` when needed. Provider rows expose status, provider model id, context length, maximum completion tokens, pricing, supported parameters, tool support and free-tier state when the upstream reports them. Missing values stay missing.

Activation still follows the Phase 3 rule: the model must pass `HostedModelCatalog` validation and be listed in `HF_HOSTED_ALLOWED_MODELS`, with `HF_HOSTED_ENABLED=true` and `HF_TOKEN` present. The detail endpoint explains the exact state (`hosted`, `allowlist_required`, `local_candidate`, `gated`, `unsupported`) and never enables anything. A frontend user cannot change backend configuration.

### Unified model lifecycle (Phase 5)

`app/services/model_status.py` maps discovery and execution metadata to one lifecycle state:

| State | Meaning |
| --- | --- |
| `DISCOVERED` | Found on the Hub, with no stronger execution state |
| `HOSTED_READY` | Metadata qualifies for hosted inference, but hosted inference is off on this server |
| `LOCAL_CANDIDATE` | May fit the browser runtime; not installed or tested |
| `CONFIGURATION_REQUIRED` | Hosted inference is enabled, but this model is not allowlisted |
| `CONFIGURED_UNVERIFIED` | Present in the executable catalogue without complete metadata verification |
| `MODEL_VERIFIED` | Provider metadata confirms the configured model id |
| `INFERENCE_VERIFIED` | An explicit operator check succeeded for the current provider mapping |
| `UNAVAILABLE` | Confirmed missing, unsupported, gated or behind an unavailable provider |

Each Hub detail response carries `status.readiness`: Hub discovery, provider mapping, provider connectivity, model id, hosted configuration and actual inference. Each value is confirmed, not confirmed or not checked. Metadata checks never set the inference level.

`/api/v1/models` now adds `status`, `status_label`, `inference_verified`, `inference_verified_at`, `last_inference_attempt`, `verification_checked_at`, `provider_last_checked` and `hosted_provider` to the existing verification fields. These additions do not change routing or the allowlist.

### Inference verification record

`HF_INFERENCE_VERIFICATION_FILE` is empty by default. When set, `InferenceVerificationStore` reads a bounded JSON file and accepts only sanitised attempt fields. A record matches only when its public model id, downstream provider and provider model id all match the current executable mapping. A failure or a previous provider does not verify the model.

The operator command `backend/scripts/verify_hosted_model.py` is opt-in and never imported by the app:

- requires `--confirm-paid-request`;
- requires an already configured, allowlisted model;
- makes one short non-streaming request and never retries;
- records model, provider, timestamp, status, response status and duration;
- stores no prompt, response text, token or headers;
- maps auth, credits, model availability, timeout and rate-limit failures to separate attempt states.

The Model Hub detail view exposes a copyable `HF_HOSTED_ENABLED` / `HF_HOSTED_ALLOWED_MODELS` snippet when configuration is required. The optional provider pin comes from validated Hub metadata. The snippet never contains `HF_TOKEN`.

### Browser-local ONNX models (Phase 6)

A separate catalogue, `LocalModelCatalogue` (`backend/app/services/local_catalogue.py`), serves `GET /api/v1/local-models` and `GET /api/v1/local-models/{model_id}`. It reads only public Hugging Face metadata and repository file trees. It never downloads weights, runs remote code or starts inference.

A model is `LOCAL_READY` and installable only when all of these hold:

- repository is not gated;
- a full 40-character commit SHA is present;
- the file tree is readable;
- no custom Python code or `auto_map` is required;
- the architecture or model type is in the verified Transformers.js set;
- the pipeline task is text-generation or text2text-generation;
- `config.json` is present and readable;
- tokenizer files are present;
- at least one ONNX file with a recognised quantization is present;
- the quantization has a confirmed runtime dtype;
- the repository declares the Transformers.js runtime.

Otherwise the model is reported as `LOCAL_COMPATIBLE`, `LOCAL_CANDIDATE`, `UNSUPPORTED`, `GATED` or `UNKNOWN`. Parameter count is never used as the compatibility rule.

The frontend installs a chosen quantization by its pinned revision using `https://huggingface.co/{repo}/resolve/{revision}/{path}`. The install worker downloads and caches the files; the inventory stores the pinned revision, quantization, required files, artifacts and timestamps in browser `localStorage`. The existing Transformers.js worker loads the installed model by revision, selects WebGPU or WASM from an actual adapter check, streams tokens, supports cancellation and disposes pipelines. Local chat requests stay in the browser and never reach the cloud backend.

### Caching and failure behaviour

- Results and details share a bounded in-process LRU cache, default TTL 300 seconds.
- Identical concurrent requests use single-flight protection, so one upstream call fills one cache entry.
- Hub requests have an 8 second timeout, bounded response reads and limited retries for transient transport failures. `429` and other client errors are not retried.
- Discovery is rate limited per user or hashed IP (default 30 per minute, kind `hub`).
- Failures are isolated: the page shows an error and retry control, while `/api/v1/models`, chat and existing providers keep working.

### Security

- Outbound hosts are fixed constants; no user-supplied URL is fetched.
- Model ids, authors, libraries, licences, sorts, cursors and search text are pattern-validated and length-limited.
- `HF_TOKEN`, when configured, is sent only to the two official hosts. It is never returned, logged or included in an error. Verification records and configuration snippets contain no token.
- Model-card HTML, scripts and styles are removed before plain text is returned; remote descriptions are treated as untrusted. File listings are names only; no repository code is executed.
- Saved models are device-local summaries (`emberline.hub.saved.v1`) and have no effect on routing.

## Backend

```text
backend/app
├── api/routes/       health, meta, chat, conversations, documents, images, account, model_hub, audio
├── audio/            typed ASR/TTS interfaces, validation, providers, capability router
├── auth/             Supabase token verification dependency
├── core/             settings, errors, rate limit, concurrency, middleware, upload validation
├── database/         SQLAlchemy models and async session factory
├── providers/        base interface, xAI, Gemini, Groq, Hugging Face, router, Cloudflare images
├── storage/          private Supabase Storage client
├── schemas/          Pydantic v2 request/response models
└── services/         OCR, context planner, document index, conversations, SSE helpers
```

### Provider interface

`app/providers/base.py` defines `ChatProvider`:

- `stream_response(turns, model, system)` — owns the upstream response; closing the generator closes it
- `generate_response(...)`
- `analyze_image(image, prompt, model)`
- `health_check()`
- `model_capabilities(model)` (text, vision, streaming, context, image types)
- `aclose()` to release the HTTP client

`ModelRouter` owns an allowlist. Requests can only select an ID from `GET /api/v1/models`. Each public ID maps to a remote model ID from environment configuration. If a provider key is absent, the model is not listed. There is no silent fallback: fallback requires the server flag, a client opt-in, a configured model with the same capability, and labelled `warning`/`provider` events.

Hugging Face hosted models are validated, not assumed. `HF_HOSTED_ALLOWED_MODELS` lists `org/model` entries, optionally pinned with `org/model@provider`. At startup and on refresh, the backend reads each model's Hub `inferenceProviderMapping`, keeps only live text-generation providers with a provider-specific model id and an acceptable licence, and caches the result. Public ids use the `hf:` prefix (for example `hf:org/model`); the router id is `org/model:provider` and the provider model id stays server-side. Each model exposes `execution_mode` (`cloud` or `hosted`) and provider metadata. Hosted inference is off unless `HF_HOSTED_ENABLED=true`, `HF_TOKEN` and a non-empty allowlist are all present.

To add a custom or self-hosted model later: implement `ChatProvider`, add it to the router's provider map and catalog, and expose its model IDs. The frontend needs no change because it reads `/api/v1/models`.

### Streaming protocol

`POST /api/v1/chat/stream` returns `text/event-stream`:

```text
event: meta     data: {request_id, model, provider, vision, context, retrieval, retrieval_scope, retrieval_metadata}
event: warning  data: {message}          (context, persistence or fallback notice)
event: sources  data: {sources: [{document_id, filename, page, chunk_index, retrieval, score, snippet, collection}], retrieval, retrieval_metadata, retrieval_scope}
event: provider data: {provider, model}  (only when a labelled fallback is used)
event: delta    data: {text}
event: done     data: {text, conversation_id, model, stopped?}
event: error    data: {code, message}
```

Request body: `messages[]` (role, content, images as base64+mime), optional `model`, `conversation_id`, `system`, `request_id`, `document_ids`, `allow_fallback`, `project_id`, `context_scope` (`auto`|`project`|`collection`|`global`) and `collection_id`. The backend verifies ownership and enforces scope before retrieval.

The backend builds a token-aware context plan before calling the provider. It keeps the newest turns, clips an oversized final message, and sends a notice when older turns are omitted; it never sends unlimited history.

Stop: `POST /api/v1/chat/stop` with `{request_id}` sets the cancellation event. The stream checks it per delta, closes the provider generator with `aclosing`, which closes the upstream HTTP response. Closing the browser fetch also ends the generator, so cancellation does not depend on the stop request reaching the same worker.

### OCR pipeline

1. Read the upload with a hard size limit.
2. Detect the real type from magic bytes (PNG/JPEG/WEBP/GIF/PDF/DOCX/TXT), not the extension.
3. PDF: PyMuPDF page limit, embedded text first; if a page has under 20 characters, render at 200 DPI and OCR it.

### Document retrieval

`POST /api/v1/documents/ingest` extracts pages, splits them into overlapping chunks without crossing page boundaries, and stores `documents` + `document_chunks` with the owner. Search uses PostgreSQL `to_tsvector` / `plainto_tsquery` with a GIN index, scoped to the user and optional document IDs. The chat request retrieves chunks for the latest question, wraps them as untrusted reference material, and emits a `sources` event with filename, page, chunk, method, score, snippet and collection. Retrieved chunks are numbered `[S1]`, `[S2]` and the prompt allows only those markers; unknown markers are flagged in the UI. If full-text search finds nothing, the opening chunks are labelled `document_start`; if no owned content exists, the answer says so instead of inventing retrieval.

### Knowledge intelligence (Phase 12)

- **Collections:** `document_collections` and `collection_documents` (migration 002) store named groups of a user's own documents as references only, with owner-scoped RLS. Routes in `app/api/routes/documents.py` expose `/api/v1/collections` CRUD, document add/remove and `/api/v1/collections/{id}/search`; all require a verified user token and return 404 for foreign collections or documents. Deleting a collection or removing a document keeps the document. The Knowledge Library UI (`frontend/components/library/LibraryWorkspace.tsx`) manages collections, indexing status badges, retrieval mode and scoped search.
- **Project–collection links:** migration `006_phase12_knowledge_intelligence.sql` adds `project_collections (id, user_id, project_id, collection_id, created_at)` with foreign keys, unique `(project_id, collection_id)`, indexes and RLS owner policy requiring both project and collection to belong to the user. It also adds `documents.indexing_status` (CHECK `uploaded`, `processing`, `indexed`, `partially_indexed`, `failed`), `indexing_error` and `indexed_at`. `GET /api/v1/projects/{id}/knowledge` summarizes attached collections/documents/indexing/retrieval availability; `POST/DELETE /api/v1/projects/{id}/collections` attaches or detaches collections without deleting data.
- **Scoped retrieval:** `app/services/retrieval.py` wraps lexical (`full_text` on PostgreSQL, `keyword` fallback on SQLite), semantic (configured embeddings only) and hybrid RRF; all filter by owner and optional document/collection scope, apply top-k/min-score/dedupe and report `retrieval_metadata` (`method`, `requested_mode`, `documents_searched`, `candidate_chunks`, `selected_chunks`, `fallback_reason`, `scope`, `project_id`, `collection_id`, `collection_name`, `embedding_model`, `duration_ms`). Missing embeddings return lexical with `fallback_reason: embedding_not_configured`; semantic is never claimed without embeddings.
- **Chat context:** `app/services/project_context.py` resolves `project`, `collection`, `global` and backward-compatible `auto` scopes from the authenticated user, verifies project/collection ownership and reads only authorized documents. Chat source metadata persists as `document_source` message attachments and is restored with conversations; `GET /api/v1/documents/{id}/pages` serves owner-only page text for the source viewer; `POST /api/v1/documents/{id}/reindex` retries missing embeddings idempotently.
- **Evaluation:** `app/services/retrieval_evaluation.py` builds a deterministic synthetic corpus and reports Precision@k, Recall@k, MRR, nDCG@k, owner/collection/project isolation, duplicate suppression and citation grounding. CLI: `python -m app.services.retrieval_evaluation`.
- Workspace two-column layouts use the `.ws-grid.split` modifier, not the global chat `.sidebar` class.

### Durable limits

`rate_counters` uses an atomic PostgreSQL `INSERT ... ON CONFLICT ... DO UPDATE ... RETURNING`, so limits are shared across workers and survive restarts. Without `DATABASE_URL`, an in-process fallback is used. Per-user image concurrency uses expiring slots in the same table.

### Private image storage

Generated JPEGs are uploaded with the service role to `<bucket>/<user_id>/<image_id>.jpg`; PostgreSQL stores metadata, status, idempotency key and the object path. Reads return short-lived signed URLs, and every storage call enforces the user-id path prefix. Deleting an image removes the object and the row.
4. Image: Tesseract via pytesseract.
5. DOCX: python-docx paragraphs and tables. TXT: UTF-8 with Latin-1 fallback.
6. Return per-page text, the method used per page, character count and a truncation flag. Empty results are an error, never a success.

Files stay in memory for the request. Limits: `MAX_UPLOAD_MB`, `MAX_PDF_PAGES`, `OCR_TIMEOUT_SECONDS`, `MAX_DOCUMENT_CHARS`.

### Image generation

`ImageProvider` posts multipart form data (`prompt`, `width`, and `height`) to the configured Cloudflare Workers AI FLUX.2 Klein 4B REST endpoint with the account ID and token. Aspect ratios map to fixed sizes; the model's four inference steps are fixed. The base64 image response is validated before it is returned or stored. 429 becomes an accurate quota message. When an account and database are configured, metadata and the image are stored in `generated_images`.

### Audio domain

Audio is deliberately separate from chat completions. `app/audio/interfaces.py` defines `AudioTask`, `TranscriptionRequest/Result`, `SpeechRequest/Result`, `AudioModelInfo`, `Voice` and `AudioRecommendation`. `app/audio/router.py` resolves only exact catalogue IDs: an unavailable model fails with `audio_model_unavailable`; there is no silent substitution, and a named model is never swapped for the default. `app/audio/validation.py` inspects upload bytes before any provider call (magic bytes, declared MIME, size, duration, sample rate, channels, encoding and corruption), with configurable caps.

Hosted adapters live in `app/audio/providers/`:

| Provider | Task | Endpoint | Verified behaviour |
| --- | --- | --- | --- |
| Groq | ASR | `POST /openai/v1/audio/transcriptions` | `whisper-large-v3`, `whisper-large-v3-turbo`; JSON, verbose JSON or text |
| Groq | TTS | `POST /openai/v1/audio/speech` | Orpheus models, 200-character input, WAV output |
| xAI | STT | `POST /v1/stt` | `grok-voice-transcribe-2.0`, multipart, up to 500 MB |
| xAI | TTS | `POST /v1/tts` | Requires `language`; returns base64 audio plus content type |
| Gemini | TTS | `POST /v1beta/interactions` | Unary WAV, documented prebuilt voices, `store: false` |
| Hugging Face | ASR | `POST /router/v1/audio/transcriptions` | Only operator-allowlisted repos with `HF_AUDIO_ALLOWED_MODELS` |

`AudioRouter` exposes `models`, `voices`, `transcribe`, `synthesize` and `recommendations`. Recommendations are deterministic eligibility evidence, not an accuracy or quality benchmark; they can exclude a model under a preference but never invent a measured score. Audio IDs are absent from `GET /api/v1/models` and the chat selector.

Routes live in `app/api/routes/audio.py`: `GET /models`, `GET /voices`, `POST/GET /transcriptions`, `GET/DELETE /transcriptions/{id}` and `POST /speech`. Uploads and speech calls share per-user and global leases and stricter rate-limit buckets. Audio bytes remain in request memory; transcript rows exist only when a signed-in user sends `persist=true` and persistence is configured. Speech responses use `no-store` and return only audio bytes plus model/provider metadata headers.

### Authentication and ownership

- The frontend sends the Supabase access token as `Authorization: Bearer …`.
- The backend verifies it against `GET {SUPABASE_URL}/auth/v1/user` with the anon key, caches the result for 60 seconds, and uses only the returned user ID.
- Every conversation query filters by `user_id`. Another user's conversation returns 404, not 403, so existence is not revealed.
- Supabase Row Level Security is the second layer for any direct database access.
- Guest mode: no token means no server persistence. Chat still works under a per-IP rate limit; history lives in browser storage.

### Database migrations

`supabase/migrations/0001_init.sql` is the single source of truth for the hosted database. It creates profiles, conversations, messages, generated images, preferences, usage records, indexes, triggers and RLS policies, plus the private `generated-images` storage bucket.

Additive feature migrations live in `backend/migrations/` and are applied after the base schema: `001_create_pgvector_and_embeddings.sql`, `002_create_collections.sql`, `003_create_audio_transcriptions.sql`, `004_phase11_workspace.sql`, `005_web_search_accounting.sql` and `006_phase12_knowledge_intelligence.sql`. The audio migration adds `audio_transcriptions` with owner-scoped RLS; it never stores audio bytes and no audio bucket is created. Migration 006 adds `project_collections` with RLS plus document indexing status columns; it is additive and never reruns or removes Phase 11 objects.

SQLAlchemy models in `backend/app/database/models.py` mirror that schema. Alembic is intentionally not used as a second migration path: two competing histories on a Supabase project is a common source of drift. If you move to a self-managed Postgres, you can generate an Alembic baseline from these models.

- Audio has no browser-local runtime in this release. Discovery can label an audio repo `LOCAL CANDIDATE`, but no local audio worker is shipped, and `local-only` audio preferences exclude hosted models instead of substituting one.
- Audio quality and accuracy are not measured. The catalogue exposes documented limits and provider evidence only.

## Security controls

| Control | Implementation |
| --- | --- |
| Secrets | Backend environment only; no key in any response |
| CORS | Explicit origin allowlist from `FRONTEND_ORIGINS` |
| Authentication | Supabase JWT checked server-side per request |
| Ownership | User-scoped queries plus RLS |
| Uploads | Magic-byte detection, size cap, page cap, duration/channel caps, timeouts |
| Rate limits | Durable sliding window per user or IP; stricter buckets for images and audio |
| Audio | Separate typed domain; no chat-completions route; no default retention |
| Model allowlist | Router rejects any ID not enabled by the server; audio IDs stay out of chat |
| Errors | Stable codes and safe messages; stack traces only in logs |
| SQL | SQLAlchemy parameters throughout |
| Logs | No message content or prompts are logged |

## Known limits

- Rate limits use durable PostgreSQL counters when `DATABASE_URL` is set; the in-process fallback applies only to local development without a database.
- Render free instances sleep. First request after a cold start is slow; the frontend shows a clear connection error if the API is unreachable.
- In-memory stop registry is per instance.
- Base64 chat images are sent to the model but not stored in the database; only MIME metadata is saved with the message.
- The `generated_images.image_base64` column is simple persistence, not a substitute for object storage. Enable the Supabase bucket when you need durable large galleries.

## Chat intelligence and long-context reliability (Phase 10.4)

- `backend/app/services/context.py` builds a transparent context plan from the actual model context window. The budget subtracts reserved output tokens, a safety margin, provider/role overhead, system instructions, custom instructions, document context, image token estimates and a notice reserve. The estimator (`conservative-unicode-v1`) is local, deterministic and conservative for code, JSON, Markdown, URLs, tables, numbers, symbols and non-Latin text. It makes no external token-count request and uploads no user content. Image accounting is provider-specific: `dk_gamma` (Groq Qwen 3.8 27B vision) uses 2,048 input tokens per image per Groq documentation; `dk_alpha` (Gemini) keeps the conservative 1,600-token default because Groq's Qwen value is not verified for Gemini; text-only models use 0. A chat request may include at most three images; four images are rejected before any provider call, and an oversized single image is rejected by schema and runtime size limits.
- The current user message is never clipped. If it does not fit, `/api/v1/chat/stream` returns a structured `413 input_too_large` error before any provider call and points to shorter input, a larger-context model or the Document workspace. Older history is dropped only as complete user/assistant groups with a visible warning and accurate metadata (`dropped_historical_messages`, `truncated_message_count`, `current_user_input_modified=false`, `omission_reason`, token breakdown).
- `backend/app/services/generation_profiles.py` is the single generation-profile resolver. It maps each curated identity and underlying model to provider-safe reasoning controls, sampling support, completion budget, context window and safety limit. `float` response mode (`fast`, `balanced`, `deep`) and response length (`concise`, `standard`, `detailed`: 1,024 / 4,096 / 8,192 tokens) come from the chat request and are exposed in model metadata and SSE `meta`.
- Providers receive profiles through `stream_chat`: Groq uses `max_completion_tokens` and model-specific `reasoning_effort`. For `dk_beta` (GPT-OSS 120B), Groq receives `include_reasoning: false` and does not receive `reasoning_format`. For `dk_gamma` (Qwen 3.8 27B), Groq receives `reasoning_format: hidden` and does not receive `include_reasoning`. The two transports are mutually exclusive. Gemini sends `thinkingConfig.thinkingLevel` with `includeThoughts: false` and omits temperature/top-p for Gemini 3.8 Flash; hidden thought parts are filtered before display. Groq streams only `delta.content`, so reasoning fields never enter user-facing text. xAI and Hugging Face report finish reasons on the same interface. Existing `stream_response` remains compatible for tests and older fakes.
- Completion reasons propagate as SSE `done` fields (`finish_reason`, `completion_status`, `incomplete`, `output_truncated`). A `length` finish emits a warning and marks the message incomplete; partial output is preserved and labelled. Cancelled, failed, timed-out and interrupted generations remain distinct.
- Comprehensive document-summary requests use all owned indexed chunks in document order (`load_all_chunks`). If the complete material fits, it is supplied whole with `full_document` coverage. Otherwise `long_document.py` runs a staged map-reduce summary over every indexed section and labels coverage, batch count and truncated section summaries honestly. Targeted questions keep hybrid/lexical passage retrieval. Ownership checks are unchanged.
- The frontend composer exposes response mode and length only when the selected model supports them, shows a conservative context estimate (estimated input, context limit, available response budget, room left), displays actual model/provider/context/limits, and gives explicit warnings for omitted history, oversized input, incomplete retrieval and truncated output. `dk_delta` is labelled as a lightweight 0.5B browser-local model with about 4K context, 256 output tokens, 6,000 input characters and 12 previous messages; it rejects oversized current input instead of slicing it and never switches to a hosted provider.
- The evaluation harness lives in `backend/app/services/chat_evaluation.py`, `backend/scripts/evaluate_chat_models.py` and the versioned dataset `backend/evaluations/chat_models_v1.jsonl`. Offline and mocked modes are network-free. Live mode is manual, needs `--confirm-live`, warns about possible charges, skips unconfigured providers and never stores API secrets or input prompts.

## Phase 11 workspace, authentication and Model Forge

### Authentication and workspace shell

- Supabase Auth remains the only identity provider. `frontend/lib/supabase.ts` holds the browser client; `frontend/lib/supabase/server.ts` creates the cookie-based SSR client with the public anon key only; `frontend/proxy.ts` (Next.js 16 proxy) refreshes cookies, redirects unauthenticated visitors away from protected routes to `/sign-in?next=...`, and sends signed-in users away from `/sign-in` and `/sign-up`. Each protected page also calls `ProtectedPage` on the server, and every backend route verifies the access token with `user_required` again.
- Protected UI routes: `/home`, `/projects`, `/projects/[id]`, `/prompts`, `/workflows`, `/memory`, `/library`, `/account`, `/forge`, `/onboarding`. `/chat` stays guest-accessible.
- Auth routes use the existing Supabase flows: `/sign-in`, `/sign-up`, `/forgot-password`, `/reset-password`, `/verify-email`; route handlers `/auth/callback` (OAuth/PKCE code exchange), `/auth/confirm` (email OTP verification), and `POST /auth/sign-out`.
- `lib/auth/redirect.ts` is the only post-auth redirect allowlist. It rejects absolute URLs, protocol-relative URLs, backslashes, control characters, credentials in URLs and unknown prefixes.
- OAuth buttons render only for providers in `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS` (subset of `google`, `github`) and only when Supabase is configured. With no Supabase public environment variables, auth pages and protected pages show an explicit "Authentication is not configured" state; no fake session is created.
- `hooks/useAuth.tsx` wraps existing Supabase browser auth for sign-in, sign-up, OAuth, password reset, password update, email resend, session refresh and sign-out. Errors are mapped by `lib/auth/errors.ts` to non-disclosing messages. Returning users whose profile already has `onboarding_completed=true` are redirected from `/onboarding` to `/home`.

### Workspace data and APIs

- Migration `backend/migrations/004_phase11_workspace.sql` adds `onboarding_completed`, preference columns, `workspaces`, `projects`, `conversations.project_id`, `project_documents`, `memory_entries`, `saved_prompts`, `prompt_versions`, `workflows`, `workflow_steps`, `workflow_runs`, `workflow_run_steps`, `forge_datasets`, `forge_experiments`, `forge_evaluations` and `forge_artifacts`. Every user-owned table has owner-scoped RLS. No model weight binaries are stored in PostgreSQL.
- API routes: `/api/v1/profile` and `/api/v1/workspace` (profile, preferences, onboarding, dashboard), `/api/v1/projects` (CRUD, archive/restore, document attach/detach, project memory), `/api/v1/prompts` (versions, restore, duplicate, render), `/api/v1/workflows` and `/api/v1/workflow-runs` (validation, explicit run, status, cancel), `/api/v1/memory` (global/project scoped CRUD and clear), `/api/v1/search` (owned conversations, projects, prompts, documents), `/api/v1/forge/*` (datasets, base models, experiments, evaluations, artifacts, promotion, rollback, overview). Existing `/api/v1/chat/stream` accepts optional `project_id` and `use_memory`.
- `services/project_context.py` resolves chat context. A conversation's project must be owned; documents requested with a project must belong to that project and user; memory is included only when the memory preference is enabled, combining the user's global memory with that project's memory only. A project attaches only its owner's documents. Deleting a project detaches conversations and removes project-scoped links/memory while keeping conversations, documents and global memory.
- Prompt Studio stores a prompt and immutable version snapshots. `render` substitutes supplied `{{variable}}` values only; missing variables stay visible and no template expression is evaluated as code.
- Workflow Studio is sequential and controlled: at most 8 fixed steps, no loops, no shell/browser/paid tools, `input_from` may only reference an earlier step, and every run has explicit user start. Execution uses the existing `ModelRouter` providers, persists real step outputs and errors, and supports cooperative cancellation (`cancel_requested` + in-process event). Failed runs record the failing step; pending later steps stay pending.
- Memory is user-controlled and off by default (`memory_enabled` defaults to false). Entries are global or project-scoped, editable and deletable individually or by scope. No private conversation is written to memory automatically.
- Account export format version 4 adds workspace, projects, saved prompts, memory entries and preferences plus workflow definitions/runs/steps and Forge datasets/experiments/evaluations/artifact metadata (no weight binaries).

### Model Forge and isolated training

- Dataset validation is pure (`backend/app/services/forge_datasets.py`): message structure/roles/chat-template shape, known or explicitly confirmed licence, source required, exact and near duplicates, PII findings with optional redaction, script mix and deterministic group-aware train/validation/test splits with integrity check. Dataset contents are never logged. Datasets are stored as metadata plus validated JSON entries; exports produce JSONL.
- Evaluation Lab compares base and candidate category/overall scores, flags improvements, regressions (`>= 0.05` drop) and critical regressions (`>= 0.15` drop), and computes `promotion_eligible` only for completed evaluations with a comparison and no critical regression.
- Promotion gate (`services/forge.py`) requires valid artifact checksum/URI/state/kind, verified licence, complete lineage, completed comparison evaluation that is eligible, no critical regressions, compatible inference format and a model card with identity, base model, licence, training method, evaluation and limitations sections. Promotion and rollback need explicit confirmation/approval and append release-history entries. Candidate identities must match `emberline:<slug>`; curated `dk_alpha`, `dk_beta`, `dk_gamma` and `dk_delta` identities are preserved and rejected as artifact identities.
- Training tooling lives only under `training/` (`forge_kit`, `scripts/forge.py`, `scripts/train_sft.py`, `scripts/evaluate_candidate.py`). It imports only pure validation/evaluation helpers from the backend and never imports training dependencies into the backend. `launch-train` and `train_sft.py` refuse without `--confirm-gpu-training`; hardware, config, licence and dataset checks run before library import or model download. Run records, logs, checksums and model cards are written under `training/artifacts/`.
- Forge UI is `/forge` with tabs for overview, base models, datasets, experiments, evaluations, registry and releases. Pages use the shared Phase 11 CSS (`frontend/app/phase11.css`).
- Training dependencies are listed only in `training/requirements/train.txt` and `training/pyproject.toml`. See `training/README.md` and `docs/PHASE_11_BASE_MODEL_RESEARCH.md`.

## Live web intelligence, product identity and confidentiality (Phase 11.3)

- Provider-neutral web research lives in `backend/app/services/web_search/`: `base.py` (provider contract), `tavily.py` (search + extraction), `service.py` (two-stage search, select, extract, normalize and budget pipeline), `security.py` (URL/DNS/redirect SSRF controls; direct fetching disabled by default until connection-level IP pinning exists), `usage.py` (process-local and durable PostgreSQL credit accounting, reservation lifecycle and cache), `types.py`, and `backend/migrations/005_web_search_accounting.sql`.
- `POST /api/v1/chat/stream` keeps the existing chat route and runtime. Optional request fields (`web_search`, `web_search_mode`, `web_search_freshness`, `web_search_depth`, `web_search_start_date`, `web_search_end_date`) are resolved server-side by `resolve_web_decision` (`off` / `manual` / opt-in `automatic`). The mode decision, confidentiality check and web_search rate limit run before any model or provider call.
- Web research runs inside the SSE stream: `meta` first, truthful `research` stages (`searching_web`, `selecting_sources`, `reading_pages`, `preparing_context`, `generating_answer`, `completed`), a `web_sources` event with real normalized sources and summary, warnings on controlled failure, then the normal answer and `done` with a `web_search` summary. Cancellation closes provider work through the existing stop/abort path.
- Evidence is re-planned through the Phase 10.4 context planner. Excluded sources are reported with reasons; Tavily's generated answer is never used and no paid fallback exists. Real `web_source` cards are stored in the existing `Message.attachments` JSON (no migration).
- `POST /api/v1/chat/web-context` returns search/extract context only for browser-local `dk_delta`; final generation remains in the browser worker and never calls a hosted model. The local path enforces the 6,000-character input budget and shows a limitation when web context does not fit.
- Product identity is centralized in `backend/app/services/product_identity.py` (creator/owner Puneeth Ram, exact answer `I was created by Puneeth Ram.`, upstream credits, `GET /api/v1/meta/public` product payload) and mirrored in `frontend/lib/brand.ts` and `frontend/lib/local-inference/model-config.ts`. The shared chat system prompt (`backend/app/services/chat.py`) includes identity and confidentiality policy. Creator questions bypass web-search decisions/limits, document/embedding retrieval and model inference on the server for `dk_alpha`, `dk_beta` and `dk_gamma`; the browser handles `dk_delta` deterministically before the local worker or network. Third-party provenance questions continue normal handling.
- Confidentiality is enforced server-side in `backend/app/api/routes/chat.py` using `backend/app/services/confidentiality.py` before model/search/document calls, with deterministic refusal, secret redaction, sanitized errors, untrusted-text wrapping and query sanitization. A matching client mirror refuses local prompts before worker/network use. See `docs/WEB_INTELLIGENCE.md`, `docs/PRODUCT_IDENTITY.md` and `docs/CONFIDENTIALITY_AND_DISCLOSURE.md`.
- Frontend: Composer Search Web controls persist in settings (`useSettings`), `useChat` handles hosted research events and the local web-context path, and `ChatMessage` renders research progress plus clickable source cards and excluded-source notes.
