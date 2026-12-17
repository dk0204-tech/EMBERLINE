# Emberline

**Intelligence, without boundaries.** An independent multimodal AI workspace created and owned by Puneeth Ram.

Emberline brings multiple AI models, multimodal capabilities, real-time web research and intelligent workflows into one workspace in a warm, dark interface. It uses real hosted inference through independent providers: xAI (Grok), Google Gemini, Groq and optionally Hugging Face Inference Providers. Answers stream from a real model, OCR runs on a real Tesseract engine, and Image Studio returns actual generated JPEGs. There are no simulated responses and no placeholder images.

Curated model identities are `dk_alpha` (Gemini), `dk_beta` (Groq text), `dk_gamma` (Groq vision) and `dk_delta` (local browser Qwen). These are display aliases: provider requests still use the real configured provider model IDs, legacy stored IDs keep resolving, and discovered Hugging Face or installed local models are not renamed. See [EMBERLINE_PHASE_10_REPORT.md](EMBERLINE_PHASE_10_REPORT.md).

- Model Hub: search, filter and sort public Hugging Face repositories, inspect real metadata, compare provider availability and save models locally
- Local Models: discover, assess, install and run browser-local ONNX text-generation models with pinned revisions
- Landing: cinematic amber composition with the CrystalizedBall core, a PlasmaWave atmosphere and a NeonGlyphs signal field
- Chat: streaming, multi-turn, stop, regenerate, edit, attachments, markdown, highlighted code
- Vision: send an image to a multimodal model through the backend
- Documents: OCR, PDF text extraction, DOCX and TXT, page separation, chunked retrieval, page-cited answers
- Storage: generated images in a private Supabase Storage bucket with signed URLs
- Images: FLUX.2 Klein 4B generation with an interactive DitherVeil preview and download
- History: Supabase when signed in, local browser storage in guest mode
- Settings: eight orb presets, quality, reduced motion, theme, account, provider status

---

## Screenshots

Local captures at 1440×900 and 390×844, with no provider keys configured. The banners show the real unconfigured state; no fake model output is displayed.

![Landing page with the Ember core](docs/screenshots/landing.png)

![Chat workspace with the GlassSurface composer](docs/screenshots/chat.png)

![Document reader with extracted text](docs/screenshots/documents.png)

![Image Studio with the DitherVeil preview](docs/screenshots/images-veil.png)

| Settings | Mobile workspace |
| --- | --- |
| ![Settings](docs/screenshots/settings.png) | ![Mobile chat](docs/screenshots/mobile-chat.png) |

More captures and notes are in [`docs/screenshots/`](docs/screenshots/README.md). Capture your own deployment after the verification steps in [DEPLOYMENT.md](docs/DEPLOYMENT.md#7-verify-every-feature-in-production). The browser and Next.js development overlays are not part of the product.

---

## What is real, and what is limited

| Capability | State |
| --- | --- |
| Text inference and streaming | Real provider call (xAI, Gemini, Groq or Hugging Face) when a key is configured |
| Multi-turn context | Real; token-aware trimming keeps the newest turns and reports omissions |
| Vision | Real multimodal input (base64 image reaches the provider) |
| Provider routing | Allowlisted, capability-aware; fallback is opt-in and labelled |
| Cancellation | Stop signals the backend, which closes the upstream request |
| OCR | Real Tesseract 5 in the backend Docker image |
| PDF extraction | Real PyMuPDF text extraction, OCR for scanned pages |
| Image generation | Real Cloudflare Workers AI call, real JPEG returned |
| Speech-to-text | Real hosted call (Groq, xAI, Gemini or allowlisted Hugging Face) when that audio provider is configured |
| Text-to-speech | Real hosted call (Groq, xAI or Gemini) when that provider is configured |
| Voice notes in chat | Explicit microphone recording or upload, transcript reviewed before sending; audio is never sent to a text model |
| Audio retention | None by default; transcript text can be saved to your own account when you opt in |
| Document Q&A | PostgreSQL full-text retrieval over owned chunks, with page references |
| Conversation persistence | Real Supabase/Postgres when configured; local storage in guest mode |
| Image storage | Private Supabase bucket; PostgreSQL holds metadata only |
| Model discovery | Real public Hugging Face Hub and Inference Providers metadata; no weights downloaded, no inference |
| Rate limits | Durable PostgreSQL counters shared across workers; local fallback without a database |
| Auth | Real Supabase email/password when configured |
| Tests | Backend mocked-provider tests and frontend unit tests; no live-provider tests and no paid inference in automated checks |

No live provider call is made in automated tests. Configure keys and run the production checklist before you claim a provider works.

---

## Architecture

```text
frontend/ (Next.js App Router on Vercel)
   │  JSON + SSE
   ▼
backend/ (FastAPI in Docker on Render, Tesseract installed)
   ├── xAI / Gemini / Groq / Hugging Face streaming providers (server keys only)
   ├── Capability router, context planner and durable rate limits
   ├── Hugging Face Model Hub discovery (read-only metadata, separate from execution)
   ├── Browser-local ONNX model catalogue and pinned-revision installer
   ├── Cloudflare Workers AI image adapter + private Supabase Storage
   ├── Audio domain (ASR, TTS, voice metadata) with typed audio-only providers
   ├── OCR, PDF extraction and document retrieval service
   └── Supabase PostgreSQL (SQLAlchemy async + asyncpg)
```

- Provider abstraction: `backend/app/providers/base.py`
- Allowlisted model router: `backend/app/providers/router.py`
- SSE chat endpoint: `backend/app/api/routes/chat.py`
- Model Hub discovery: `backend/app/services/model_hub.py`, `frontend/components/hub/`
- Visual components: `frontend/components/ai/`
- Full details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

### Model Hub discovery versus execution

The Hub page at `/models` reads public Hugging Face metadata. It is not the chat model selector and cannot enable inference. `GET /api/v1/models` remains the only executable catalogue. A discovered repository receives one compatibility label: `HOSTED READY`, `LOCAL CANDIDATE`, `DISCOVERABLE`, `UNSUPPORTED`, `GATED` or `UNKNOWN`.

The detail view also shows a lifecycle state: `DISCOVERED`, `HOSTED_READY`, `LOCAL_CANDIDATE`, `CONFIGURATION_REQUIRED`, `CONFIGURED_UNVERIFIED`, `MODEL_VERIFIED`, `INFERENCE_VERIFIED` or `UNAVAILABLE`. Provider metadata can reach `MODEL_VERIFIED`. Only an explicit operator command can reach `INFERENCE_VERIFIED`. Hosted models still require `HF_HOSTED_ALLOWED_MODELS`; local candidates are not downloaded or installed. Saved models live in this browser only.

### Audio

Audio has its own domain at `backend/app/audio/` and its own routes under `/api/v1/audio`. It is never routed through `ChatProvider` or the chat-completions endpoint. The `/audio` page transcribes recordings, generates speech with documented voices, and lists only audio models Emberline can actually execute or attest. Microphone capture needs an explicit click, shows a recording indicator, and transmits only when you press Transcribe. Audio bytes are processed in memory and are not stored; a transcript is saved only when you opt in while signed in. See [EMBERLINE_PHASE_9_REPORT.md](EMBERLINE_PHASE_9_REPORT.md).

### Live web research, identity and confidentiality (Phase 11.3)

Optional server-controlled live web research uses Tavily search and extraction, with no provider-generated answers and no paid fallback. Search modes are `off`, `manual` and opt-in `automatic`; the composer has a Search Web toggle, freshness, depth and custom date controls. Real source cards show title, domain, URL, published and retrieved dates, description and relevance. `dk_delta` retrieves web context through `POST /api/v1/chat/web-context` as text but still generates in the browser. Product identity (creator/owner Puneeth Ram, tagline "Intelligence, without boundaries.") is centralized and tested. Confidentiality is enforced server-side before model or search calls, with a matching local policy. See [docs/WEB_INTELLIGENCE.md](docs/WEB_INTELLIGENCE.md), [docs/PRODUCT_IDENTITY.md](docs/PRODUCT_IDENTITY.md) and [docs/CONFIDENTIALITY_AND_DISCLOSURE.md](docs/CONFIDENTIALITY_AND_DISCLOSURE.md). Live Tavily access is not verified until an operator configures a key and runs a real request.

### Browser-local models

The `/models/local` page discovers Hugging Face repositories that ship ONNX weights for Transformers.js text generation. Discovery reads metadata only; weights are never downloaded during search or detail viewing. A model is installable only when it has an immutable 40-character commit SHA, a supported architecture, a tokenizer, a recognised ONNX quantization and the Transformers.js runtime tag. Installations are pinned to that exact revision and run through the existing browser worker with WebGPU or a WASM fallback. Local chat requests never reach the cloud backend. See [EMBERLINE_PHASE_6_REPORT.md](EMBERLINE_PHASE_6_REPORT.md).

To make one approved hosted inference check (it may incur charges, and it never retries):

```bash
cd backend
python scripts/verify_hosted_model.py \
  --model org/model \
  --confirm-paid-request
```

Set `HF_INFERENCE_VERIFICATION_FILE` to a writable path to show the timestamp in the Hub. The record stores no prompt, response text or token. See [EMBERLINE_PHASE_5_REPORT.md](EMBERLINE_PHASE_5_REPORT.md).

### Technology

**Frontend:** Next.js 15 (App Router), React 19, strict TypeScript, Tailwind CSS, OGL, React Bits components (CrystalizedBall, DitherVeil, GlassSurface, NeonGlyphs, PlasmaWave), Lucide, react-markdown + remark-gfm, react-syntax-highlighter, Supabase JS/SSR.

**Backend:** Python, FastAPI, Pydantic 2, Uvicorn, HTTPX, SQLAlchemy 2 async, asyncpg, PyMuPDF, Pillow, pytesseract, python-docx, Tesseract 5.

**Services:** Vercel Hobby, Render free Docker web service, Supabase free (Postgres + Auth + RLS + private Storage), Google Gemini free tier, optional Groq free tier, optional xAI credits, Cloudflare Workers AI free allocation.

---

## Project structure

```text
.
├── frontend/
│   ├── app/                 page.tsx, chat/, images/, models/, models/local/, settings/, privacy/
│   ├── components/
│   │   ├── ai/              CrystalizedBall, DitherVeil, GlassSurface, NeonGlyphs, PlasmaWave + CSS
│   │   ├── chat/            workspace, composer, sidebar, messages, OCR panel
│   │   ├── hub/             Model Hub search, cards, detail panel
│   │   ├── local/           Local model discovery, install and storage UI
│   │   ├── image-studio/
│   │   ├── landing/
│   │   ├── settings/
│   │   └── shared/
│   ├── hooks/               auth, settings, chat, media query
│   ├── lib/                 api, brand, types, hub, guest store, presets, image
│   ├── tests/
│   ├── package.json
│   └── .env.example
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/routes/
│   │   ├── core/
│   │   ├── providers/
│   │   ├── services/
│   │   ├── models/          (SQLAlchemy models live in database/models.py)
│   │   ├── schemas/
│   │   ├── database/
│   │   ├── auth/
│   │   └── utils/           (shared validation lives in core/security.py)
│   ├── tests/
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .env.example
├── supabase/migrations/0001_init.sql, 0002_phase2.sql
├── docs/                    ARCHITECTURE, DEPLOYMENT, SECURITY, PROVIDER_CONFIGURATION, TESTING, THIRD_PARTY_NOTICES
├── .github/workflows/ci.yml
├── render.yaml
└── README.md
```

---

## Local setup

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env: add XAI_API_KEY and/or GEMINI_API_KEY/GROQ_API_KEY,
# HF_TOKEN with HF_HOSTED_ENABLED=true for hosted Hugging Face models,
# optionally CLOUDFLARE_*, SUPABASE_* and DATABASE_URL
uvicorn app.main:app --reload --port 8000
```

Check:

```bash
curl http://127.0.0.1:8000/health/live
curl http://127.0.0.1:8000/api/v1/models
open http://127.0.0.1:8000/docs
```

Tesseract on the host (needed for local image OCR; the Docker image includes it):

```bash
# macOS
brew install tesseract
# Debian/Ubuntu
sudo apt-get install tesseract-ocr tesseract-ocr-eng
# Windows: install the UB Mannheim build and add it to PATH
```

PDF text extraction and TXT/DOCX work without Tesseract. Scanned images return a clear `ocr_unavailable` error until it is installed.

### 2. Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
# NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
npm run dev
```

Open http://localhost:3000.

### 3. Optional account and persistence

Add the Supabase values to both `.env` files and run the migrations in order: `0001_init.sql`, `0002_phase2.sql`, `0003_safety.sql`. `0004_drop_legacy_image_base64.sql` is a separate manual step that is safe only after the image backfill is verified. Create a private `generated-images` bucket. Without them the app runs in guest mode: chat works, history is local, the account button explains why sign-in is unavailable.

---

## Environment variables

### Backend (`backend/.env`)

| Variable | Required | Purpose |
| --- | --- | --- |
| `ENVIRONMENT` | no | `development` or `production` |
| `FRONTEND_ORIGINS` | yes in production | Comma-separated CORS allowlist |
| `XAI_API_KEY` | one provider | xAI key (Grok; separate from Groq) |
| `XAI_MODEL` | no | Default `grok-4.7`; confirm with xAI |
| `GEMINI_API_KEY` | one provider | Google AI Studio key |
| `GEMINI_MODEL` | no | Default `gemini-3.8-flash`; confirm current free tier |
| `GROQ_API_KEY` | optional | Enables Groq models |
| `GROQ_TEXT_MODEL` | optional | Default `openai/gpt-oss-120b` |
| `GROQ_VISION_MODEL` | optional | Default `qwen/qwen3.8-27b` |
| `HF_TOKEN` | optional | Hugging Face token with Inference Providers permission |
| `HF_HOSTED_ENABLED` | no | Default `false`; must be `true` to enable hosted models |
| `HF_HOSTED_ALLOWED_MODELS` | optional | Comma-separated `org/model` or `org/model@provider` entries |
| `HF_HOSTED_DEFAULT_MODEL` | optional | Preferred hosted model when it is the only provider |
| `HF_HOSTED_REQUEST_TIMEOUT` | no | Default `60` seconds |
| `HF_INFERENCE_VERIFICATION_FILE` | optional | Operator-owned JSON record of explicit inference checks; empty by default |
| `HF_AUDIO_ALLOWED_MODELS` | optional | Comma-separated audio repos allowlisted for hosted ASR via Hugging Face |
| `AUDIO_ENABLED` | no | Default `true`; set `false` to disable the audio domain |
| `AUDIO_MAX_UPLOAD_MB` | no | Default `25`; also capped by the provider and server limits |
| `AUDIO_MAX_DURATION_SECONDS` | no | Default `600` |
| `AUDIO_TIMEOUT_SECONDS` | no | Upstream audio request timeout, default `120` |
| `AUDIO_RATE_LIMIT_PER_MINUTE` | no | Transcription requests per user/IP per minute, default `12` |
| `AUDIO_SPEECH_RATE_LIMIT_PER_MINUTE` | no | Speech requests per user/IP per minute, default `12` |
| `AUDIO_MAX_CONCURRENT_PER_USER` | no | Default `2` |
| `AUDIO_GLOBAL_CONCURRENT` | no | Default `6` |
| `AUDIO_DEFAULT_TRANSCRIPTION_MODEL` | no | Default `groq/whisper-large-v3` |
| `AUDIO_DEFAULT_SPEECH_MODEL` | no | Default `groq/canopylabs/orpheus-v1-english` |
| `AUDIO_DEFAULT_VOICE` | no | Default `autumn` (Groq Orpheus) |
| `HUB_CACHE_TTL_SECONDS` | no | Discovery cache lifetime, default `300` |
| `HUB_REQUEST_TIMEOUT_SECONDS` | no | Hub metadata timeout, default `8` |
| `HUB_RATE_LIMIT_PER_MINUTE` | no | Discovery requests per user/IP per minute, default `30` |
| `HUB_README_MAX_BYTES` | no | Maximum model-card bytes read, default `64000` |
| `CLOUDFLARE_ACCOUNT_ID` | for images | Workers AI account |
| `CLOUDFLARE_API_TOKEN` | for images | Workers AI token |
| `CLOUDFLARE_IMAGE_MODEL` | no | default `@cf/black-forest-labs/flux-2-klein-4b` |
| `SUPABASE_URL` | for auth | Supabase project URL |
| `SUPABASE_ANON_KEY` | for auth | Used to verify user tokens |
| `SUPABASE_SERVICE_ROLE_KEY` | for storage | Backend only; uploads, deletion, account removal |
| `SUPABASE_STORAGE_BUCKET` | no | Default `generated-images` (private) |
| `DATABASE_URL` | for history | Supabase session pooler URI |
| `ALLOW_PROVIDER_FALLBACK` | no | Default false; labelled fallback only |
| `RETRIEVAL_CHUNKS` | no | Document chunks per answer, default 6 |
| `MAX_UPLOAD_MB` | no | default 10 |
| `MAX_PDF_PAGES` | no | default 20 |
| `ALLOW_GUEST` | no | default true |
| `REQUEST_TIMEOUT_SECONDS` | no | model timeout, default 90 |
| `OCR_TIMEOUT_SECONDS` | no | default 60 |

### Frontend (`frontend/.env.local` or Vercel)

| Variable | Required | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | yes | Render URL or local backend |
| `NEXT_PUBLIC_SUPABASE_URL` | for auth | Public Supabase URL |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | for auth | Public anon key |

Only `NEXT_PUBLIC_*` values reach the browser, and they contain no secrets.

### Where each key comes from

| Key | Source |
| --- | --- |
| `XAI_API_KEY` | https://console.x.ai |
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
| `GROQ_API_KEY` | https://console.groq.com/keys |
| `HF_TOKEN` | https://huggingface.co/settings/tokens (Inference Providers permission) |
| `CLOUDFLARE_ACCOUNT_ID` / `CLOUDFLARE_API_TOKEN` | Cloudflare dashboard → Workers AI; token needs Workers AI Read |
| `SUPABASE_*` | Supabase → Project Settings → API |
| `DATABASE_URL` | Supabase → Project Settings → Database → Session pooler |

---

## API

Base path: `/api/v1`. Interactive docs at `/docs`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health/live` | Liveness |
| GET | `/health/ready` | Database, OCR, inference, image checks |
| GET | `/api/v1/config/public` | Non-secret capability flags |
| GET | `/api/v1/models` | Executable, allowlisted models with capabilities |
| GET | `/api/v1/models/discover` | Public Hub discovery (`q`, `task`, `author`, `provider`, `library`, `license`, `min_parameters`, `max_parameters`, `sort`, `limit`, `cursor`) |
| GET | `/api/v1/models/discover/{model_id}` | Repository metadata, provider mapping and activation state |
| GET | `/api/v1/health/providers` | Configured/available status per provider |
| POST | `/api/v1/chat/stream` | SSE streaming chat (context + document retrieval) |
| POST | `/api/v1/chat/stop` | Cancel a request by `request_id` |
| GET/POST | `/api/v1/conversations` | List or create (auth) |
| GET/PATCH/DELETE | `/api/v1/conversations/{id}` | Read, rename, delete (owner only) |
| POST | `/api/v1/ocr` | Multipart OCR / document extraction |
| POST | `/api/v1/documents/ingest` | Chunk and index an owned document |
| GET/DELETE | `/api/v1/documents`, `/{id}` | List or delete owned documents |
| POST | `/api/v1/documents/search` | Full-text retrieval with page references |
| POST | `/api/v1/vision/analyze` | Multipart image + prompt |
| POST | `/api/v1/images/generate` | Prompt + aspect ratio, idempotency key |
| GET | `/api/v1/images/history` | Signed URLs for the signed-in user |
| GET | `/api/v1/audio/models` | Executable audio catalogue and selection evidence (`task`) |
| GET | `/api/v1/audio/voices` | Documented or provider-returned voices for a speech model |
| POST | `/api/v1/audio/transcriptions` | Multipart audio transcription; optional opt-in persistence |
| GET | `/api/v1/audio/transcriptions` | Saved transcripts for the signed-in user |
| GET/DELETE | `/api/v1/audio/transcriptions/{id}` | Read or delete one owned transcript |
| POST | `/api/v1/audio/speech` | Text-to-speech; returns audio bytes with `no-store` |
| GET/DELETE | `/api/v1/account/export`, `/api/v1/account` | Account export or deletion |

Error shape:

```json
{ "error": { "code": "provider_rate_limited", "message": "The Gemini free-tier limit is reached. Please wait and try again." } }
```

---

## Tests

Backend:

```bash
cd backend
pytest
```

Covers health, public config, model allowlist and routing, xAI streaming/vision/errors, context trimming, document chunking and owner-scoped retrieval, private storage paths and signed URLs, upload signature validation, size and page limits, PDF/TXT/DOCX extraction, OCR error paths, Cloudflare adapter success/quota/configuration, auth failure modes, conversation CRUD, ownership isolation, persistence, and Model Hub search, filters, sorting, pagination, detail lookup, compatibility labels, caching, timeouts, outages, rate limits, token secrecy and catalogue isolation.

Frontend:

```bash
cd frontend
npm run test
npm run lint
npm run typecheck
npm run build
```

Covers guest storage, title derivation, SSE parsing, stream error handling, brand and presets, plus Model Hub formatting, query parameters, saved models, cards, detail/readiness states, activation configuration snippets and model selector metadata.

Not covered automatically: live provider calls (need your keys), real Supabase RLS and two-user isolation, real Tesseract OCR on the host, Docker startup on this machine, real WebGL rendering and browser end-to-end flows. See [docs/TESTING.md](docs/TESTING.md) for the manual checks and exact evidence to record.

---

## Deployment

Full step-by-step guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Short version:

1. Create Supabase, run `supabase/migrations/0001_init.sql` then `0002_phase2.sql`, create a private `generated-images` bucket, copy URL, anon key, service key and session-pooler URI.
2. Create an xAI key and/or Gemini/Groq keys, plus Cloudflare Workers AI credentials.
3. Render → Blueprint → `render.yaml` (Docker, `backend/`, Tesseract installed) → set environment variables → deploy.
4. Vercel → import repo → root directory `frontend` → set `NEXT_PUBLIC_*` → deploy.
5. Put the Vercel origin in Render's `FRONTEND_ORIGINS`; put the Vercel domain in Supabase Site URL.
6. Verify every feature with the checklist.

---

## Troubleshooting

See the detailed table in [DEPLOYMENT.md](docs/DEPLOYMENT.md#10-troubleshooting). Common cases:

- **"No AI provider is configured"** — no model key on the backend. Set one and restart.
- **CORS error** — the exact Vercel origin is missing from `FRONTEND_ORIGINS`.
- **503 `persistence_not_configured`** — `DATABASE_URL` is empty; guest mode still works.
- **OCR unavailable** — Tesseract is not installed. Use the Dockerfile.
- **429 from a provider** — free-tier quota reached; the UI shows the provider's message.
- **Blank orb** — WebGL is unavailable; a local gradient fallback appears.

---

## Security and privacy

- Provider keys live only in the backend environment.
- CORS is an explicit allowlist.
- Uploads are checked by magic bytes, size and page count; files are processed in memory.
- Every conversation query is user-scoped; RLS protects direct database access.
- Model IDs are server-allowlisted; hidden or paid models cannot be selected.
- Rate limits are durable PostgreSQL counters per user or hashed IP, stricter for image generation and uploads.
- Images live in a private bucket; every object path starts with the verified user ID.
- Logs contain no prompts, tokens, document text or provider bodies. See [docs/SECURITY.md](docs/SECURITY.md).
- Free tiers can use submitted content to improve the provider's products. This is disclosed in `/privacy`. Do not submit confidential material without checking the provider's current terms.

---

## Third-party notices and licence

Five visual components come from **React Bits** by DavidHDev under the **MIT licence plus the Commons Clause**:

- CrystalizedBall — https://reactbits.dev/animations/crystalized-ball
- DitherVeil — https://reactbits.dev/animations/dither-veil
- GlassSurface — https://reactbits.dev/components/glass-surface
- NeonGlyphs — https://reactbits.dev/animations/neon-glyphs
- PlasmaWave — https://reactbits.dev/animations/plasma-wave
- Source repository — https://github.com/DavidHDev/react-bits

Copyright (c) DavidHDev and React Bits contributors. These components are used inside the Emberline application, not redistributed as a standalone component product. See [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md) for the full notice, including the PyMuPDF AGPL note.

The rest of this project is provided as an application scaffold for the operator to licence as they choose. Product name, colours and copy are original to Emberline.

---

## Product identity

Emberline was created and owned by **Puneeth Ram**. Its tagline is **"Intelligence, without boundaries."** Identity facts live in `backend/app/services/product_identity.py` (server source of truth), `frontend/lib/brand.ts` and the local prompt in `frontend/lib/local-inference/model-config.ts`. Upstream credits: Gemini by Google, GPT-OSS by OpenAI, Qwen by Alibaba's Qwen team; Emberline does not claim to have trained foundation models. See [docs/PRODUCT_IDENTITY.md](docs/PRODUCT_IDENTITY.md).

Emberline is not affiliated with OpenAI, Google, Cloudflare, Supabase, or React Bits.

**Confidentiality note:** the public GitHub repository exposes the source code. Chat confidentiality protects secrets and sensitive operational details but cannot make public source code secret; make the repository private if source confidentiality is required. See [docs/CONFIDENTIALITY_AND_DISCLOSURE.md](docs/CONFIDENTIALITY_AND_DISCLOSURE.md).
