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
| `/settings` | one small CrystalizedBall preview |

## Backend

```text
backend/app
├── api/routes/       health, meta, chat, conversations, documents, images, account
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
event: meta     data: {request_id, model, provider, vision, context, retrieval}
event: warning  data: {message}          (context, persistence or fallback notice)
event: sources  data: {sources: [{document_id, filename, page}], retrieval}
event: provider data: {provider, model}  (only when a labelled fallback is used)
event: delta    data: {text}
event: done     data: {text, conversation_id, model, stopped?}
event: error    data: {code, message}
```

Request body: `messages[]` (role, content, images as base64+mime), optional `model`, `conversation_id`, `system`, `request_id`, `document_ids`, `allow_fallback`.

The backend builds a token-aware context plan before calling the provider. It keeps the newest turns, clips an oversized final message, and sends a notice when older turns are omitted; it never sends unlimited history.

Stop: `POST /api/v1/chat/stop` with `{request_id}` sets the cancellation event. The stream checks it per delta, closes the provider generator with `aclosing`, which closes the upstream HTTP response. Closing the browser fetch also ends the generator, so cancellation does not depend on the stop request reaching the same worker.

### OCR pipeline

1. Read the upload with a hard size limit.
2. Detect the real type from magic bytes (PNG/JPEG/WEBP/GIF/PDF/DOCX/TXT), not the extension.
3. PDF: PyMuPDF page limit, embedded text first; if a page has under 20 characters, render at 200 DPI and OCR it.

### Document retrieval

`POST /api/v1/documents/ingest` extracts pages, splits them into overlapping chunks without crossing page boundaries, and stores `documents` + `document_chunks` with the owner. Search uses PostgreSQL `to_tsvector` / `plainto_tsquery` with a GIN index, scoped to the user and optional document IDs. The chat request retrieves chunks for the latest question, wraps them as untrusted reference material, and emits a `sources` event with filename and page. If full-text search finds nothing, the opening chunks are labelled `document_start`; if no owned content exists, the answer says so instead of inventing retrieval.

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

### Authentication and ownership

- The frontend sends the Supabase access token as `Authorization: Bearer …`.
- The backend verifies it against `GET {SUPABASE_URL}/auth/v1/user` with the anon key, caches the result for 60 seconds, and uses only the returned user ID.
- Every conversation query filters by `user_id`. Another user's conversation returns 404, not 403, so existence is not revealed.
- Supabase Row Level Security is the second layer for any direct database access.
- Guest mode: no token means no server persistence. Chat still works under a per-IP rate limit; history lives in browser storage.

### Database migrations

`supabase/migrations/0001_init.sql` is the single source of truth for the hosted database. It creates profiles, conversations, messages, generated images, preferences, usage records, indexes, triggers and RLS policies, plus the private `generated-images` storage bucket.

SQLAlchemy models in `backend/app/database/models.py` mirror that schema. Alembic is intentionally not used as a second migration path: two competing histories on a Supabase project is a common source of drift. If you move to a self-managed Postgres, you can generate an Alembic baseline from these models.

## Security controls

| Control | Implementation |
| --- | --- |
| Secrets | Backend environment only; no key in any response |
| CORS | Explicit origin allowlist from `FRONTEND_ORIGINS` |
| Authentication | Supabase JWT checked server-side per request |
| Ownership | User-scoped queries plus RLS |
| Uploads | Magic-byte detection, size cap, page cap, timeouts |
| Rate limits | Sliding window per user or IP; stricter for images |
| Model allowlist | Router rejects any ID not enabled by the server |
| Errors | Stable codes and safe messages; stack traces only in logs |
| SQL | SQLAlchemy parameters throughout |
| Logs | No message content or prompts are logged |

## Known limits

- Rate limiting is in-process. With multiple Render instances, use a shared store.
- Render free instances sleep. First request after a cold start is slow; the frontend shows a clear connection error if the API is unreachable.
- In-memory stop registry is per instance.
- Base64 chat images are sent to the model but not stored in the database; only MIME metadata is saved with the message.
- The `generated_images.image_base64` column is simple persistence, not a substitute for object storage. Enable the Supabase bucket when you need durable large galleries.
