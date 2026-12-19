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
- Workspace (Phase 11): dashboard, projects with instructions and attached documents, Knowledge Library, Prompt Studio, Workflow Studio, user-controlled Memory, Model Forge, Model Hub and private account settings
- Projects and Knowledge Library: per-user projects, document upload/extraction/chunking, owner-scoped lexical and optional semantic retrieval with page-cited answers
- Knowledge Intelligence (Phase 12): named collections of owned documents, project–collection attachment and knowledge overview, project-aware chat with explicit context scope, unified lexical/semantic/hybrid retrieval with truthful fallback metadata, numbered source-grounded citations with a page source viewer, indexing status/retry, and deterministic retrieval evaluation (Precision@k, Recall@k, MRR, nDCG@k). Deleting a collection or detaching it from a project keeps documents. See [docs/PHASE12_ROADMAP.md](docs/PHASE12_ROADMAP.md) and [docs/PHASE12_IMPLEMENTATION_REPORT.md](docs/PHASE12_IMPLEMENTATION_REPORT.md).
- Prompt Studio: reusable prompts, immutable versions, variable rendering that leaves missing variables visible, duplication and delete
- Workflow Studio: up to 8 sequential text steps, explicit model per step, durable runs, cancellation, lease-based heartbeat and interrupted-run recovery
- Memory: off by default; explicit global or project-scoped notes that users can inspect, edit, delete or disable
- Model Forge: dataset validation (licence, provenance, PII, splits), experiment/evaluation records, artifact registry, promotion gate and rollback; training tooling is isolated under `training/` and never runs inside the backend API
- Web Intelligence: optional Tavily-backed search/extraction with server-side configuration, disabled by default, source citations, SSRF guards and durable PostgreSQL usage accounting (`005_web_search_accounting.sql`)
- Account lifecycle: Supabase Auth sign-up, sign-in, confirmation, password recovery/reset, session refresh, logout, protected routes, protected export and durable deletion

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
| Document Q&A | Owner-scoped lexical retrieval plus optional semantic embeddings when an embedding model is configured; hybrid/lexical method is reported, with page references |
| Projects and Knowledge Library | Real PostgreSQL-backed projects, document attach/detach, extraction, chunking and owner-scoped search; RLS in migration 004 |
| Prompt Studio | Real prompt/version persistence and safe variable rendering; missing variables stay visible |
| Workflow Studio | Real sequential execution through configured model providers when a user starts a run; durable run state, cancellation, lease recovery and retention; failed steps may be retried explicitly and are not exactly-once externally |
| User-controlled Memory | Off by default; global/project notes only when enabled; never auto-ingested from conversations or documents; deletable |
| Model Forge | Real dataset validation, metadata registry, evaluation comparison, promotion gate and rollback. No model is trained by the backend, no weights are downloaded by API requests, and metadata promotion never claims runtime verification |
| Web Intelligence | Optional Tavily search/extraction, disabled by default (`WEB_SEARCH_ENABLED=false`); direct page fetching disabled by default; no paid fallback. Live Tavily access requires an operator key and has not been live-tested here |
| Authenticated browser QA | Blocked in this checkout until a dedicated Supabase test project and disposable test user exist; see [docs/PHASE11_2_AUTH_QA.md](docs/PHASE11_2_AUTH_QA.md) |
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
   ├── Phase 11 workspace services: projects, prompts, memory, durable workflows, Model Forge metadata
   ├── Web intelligence: provider-neutral Tavily adapter, SSRF guards, durable PostgreSQL accounting (migration 005)
   ├── OCR, PDF extraction and owner-scoped lexical/semantic document retrieval
   ├── Supabase Auth token verification + owner-scoped API routes
   └── Supabase PostgreSQL (SQLAlchemy async + asyncpg, RLS migrations 001–005)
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

### Workspace, Projects, Library, Prompts, Workflows, Memory and Forge (Phase 11)

All Phase 11 workspace routes require a verified Supabase access token; ownership comes from the token, never from a client-supplied user ID. Migration `004_phase11_workspace.sql` adds workspaces, projects, project-document links, memory entries, saved prompts with immutable versions, workflows with lease-based runs, and Forge datasets/experiments/evaluations/artifacts with owner-scoped RLS.

- **Projects and Knowledge Library:** create/edit/archive projects, attach only your own documents, upload/OCR/extract PDF/TXT/DOCX, chunk and retrieve with page-cited answers. Retrieval is lexical by default; semantic fusion is used only when an embedding model is configured and reports its actual method, and the UI does not claim hybrid retrieval when embeddings are unavailable. Deleting a project detaches conversations and removes project-scoped links/memory while keeping conversations, documents and global memory.
- **Prompt Studio:** prompts store version snapshots; rendering substitutes only supplied `{{variable}}` values and leaves missing variables visible. No template expression is evaluated as code.
- **Workflow Studio:** sequential, bounded (maximum 8 steps), explicit model per step, no loops/tools/shell. Runs are durable and user-started; cancellation is cooperative and leases recover interrupted runs. Retrying an interrupted/failed step may repeat that external provider call; exactly-once provider execution is not guaranteed and is disclosed in the UI and docs.
- **Memory:** disabled by default. Only explicit user-created global or project-scoped entries are stored; conversations and documents are not auto-ingested. Disabled memory is not injected into context; deleting an entry removes the stored row.
- **Model Forge:** validates datasets (structure, provenance, licence, PII findings with optional redaction, group-aware splits) and records experiments/evaluations/artifacts. The backend API is metadata-only and never starts training or downloads weights; training tooling lives under `training/` and requires explicit GPU confirmation. Promotion is a metadata release state, not runtime verification; `runtime_verified` stays false unless actually tested.
- **Account:** Supabase Auth is the only identity provider; cookies are refreshed by `frontend/proxy.ts`, protected pages call server `ProtectedPage`, and every backend route verifies the token. Returning users who completed onboarding are redirected away from `/onboarding` to `/home`. Account export (format version 4) includes workspace, projects, prompts, memory, workflows/runs and Forge metadata; deletion explicitly removes workflow rows and cascades through the profile.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SECURITY.md](docs/SECURITY.md) and [docs/PHASE11_2_AUTH_QA.md](docs/PHASE11_2_AUTH_QA.md).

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

**Frontend:** Next.js 16 (App Router), React 19, strict TypeScript, Tailwind CSS, OGL, React Bits components (CrystalizedBall, DitherVeil, GlassSurface, NeonGlyphs, PlasmaWave), Lucide, react-markdown + remark-gfm, react-syntax-highlighter, Supabase JS/SSR.

**Backend:** Python, FastAPI, Pydantic 2, Uvicorn, HTTPX, SQLAlchemy 2 async, asyncpg, PyMuPDF, Pillow, pytesseract, python-docx, Tesseract 5.

**Services:** Vercel Hobby, Render free Docker web service, Supabase free (Postgres + Auth + RLS + private Storage), Google Gemini free tier, optional Groq free tier, optional xAI credits, Cloudflare Workers AI free allocation.

---

## Project structure

```text
.
├── frontend/
│   ├── app/                 page.tsx, chat/, images/, models/, models/local/, settings/, privacy/, home/, onboarding/, projects/, prompts/, workflows/, memory/, library/, account/, forge/, auth routes
│   ├── components/
│   │   ├── ai/              CrystalizedBall, DitherVeil, GlassSurface, NeonGlyphs, PlasmaWave + CSS
│   │   ├── chat/            workspace, composer, sidebar, messages, OCR panel
│   │   ├── hub/             Model Hub search, cards, detail panel
│   │   ├── local/           Local model discovery, install and storage UI
│   │   ├── workspace/       Onboarding, dashboard, account, protected page shell
│   │   ├── projects/        Projects and project detail
│   │   ├── library/, prompts/, workflows/, memory/, forge/, auth/
│   │   ├── image-studio/
│   │   ├── landing/
│   │   ├── settings/
│   │   └── shared/
│   ├── hooks/               auth, settings, chat, media query
│   ├── lib/                 api, brand, types, hub, guest store, presets, image, phase11-api, confidentiality
│   ├── tests/
│   ├── package.json
│   └── .env.example
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/routes/
│   │   ├── core/
│   │   ├── providers/
│   │   ├── services/        chat, web_search/, workflows, forge, projects, prompts, memory, account
│   │   ├── models/          (SQLAlchemy models live in database/models.py)
│   │   ├── schemas/
│   │   ├── database/
│   │   ├── auth/
│   │   └── utils/           (shared validation lives in core/security.py)
│   ├── migrations/          001–005 additive feature migrations
│   ├── tests/
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .env.example
├── training/                isolated Forge tooling (never installed in backend image)
├── supabase/migrations/     0001_init.sql, 0002_phase2.sql, 0003_safety.sql
├── docs/                    ARCHITECTURE, DEPLOYMENT, SECURITY, PROVIDER_CONFIGURATION, TESTING, WEB_INTELLIGENCE, PRODUCT_IDENTITY, PHASE11_2_AUTH_QA, RELEASE_CHECKLIST, PHASE11_VERIFICATION
├── .github/workflows/ci.yml eight CI jobs
├── render.yaml
├── PHASE_11_FINAL_REPORT.md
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

Add the Supabase values to both `.env` files and run the migrations in order: baseline `supabase/migrations/0001_init.sql`, `0002_phase2.sql`, `0003_safety.sql`, then additive feature migrations `backend/migrations/001_create_pgvector_and_embeddings.sql`, `002_create_collections.sql`, `003_create_audio_transcriptions.sql`, `004_phase11_workspace.sql`, `005_web_search_accounting.sql`, `006_phase12_knowledge_intelligence.sql`. Migration 006 adds `project_collections` (RLS owner policy) and document indexing status columns; it is additive and does not alter Phase 11 objects. `0004_drop_legacy_image_base64.sql` is a separate manual step that is safe only after the image backfill is verified. Create a private `generated-images` bucket. Without them the app runs in guest mode: guest chat works, history is local, the account button explains why sign-in is unavailable; Phase 11 workspace routes require a verified session.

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
| `WORKFLOW_LEASE_SECONDS` | no | Workflow worker lease heartbeat interval, default `60` |
| `WORKFLOW_QUEUED_STALE_SECONDS` | no | Grace period before an unclaimed queued run is marked interrupted, default `120` |
| `WORKFLOW_RETENTION_DAYS` | no | Terminal run retention, default `30`; active runs are never purged |
| `WORKFLOW_MAINTENANCE_INTERVAL_SECONDS` | no | Recovery/purge maintenance interval, default `300` |
| `WORKFLOW_PURGE_BATCH_LIMIT` | no | Maximum runs purged per pass, default `200` |
| `TAVILY_API_KEY` | optional (server only) | Enables Tavily search/extraction only when `WEB_SEARCH_ENABLED=true`; never expose to the frontend |
| `WEB_SEARCH_ENABLED` | no | Default `false`; web search stays off even if a key exists until explicitly enabled |
| `WEB_SEARCH_DEFAULT_MODE` | no | `off`, `manual` (default) or `automatic` |
| `WEB_SEARCH_MONTHLY_CREDIT_LIMIT` | no | Global monthly credit quota, default `1000` |
| `WEB_SEARCH_USER_MONTHLY_CREDIT_LIMIT` | no | Optional per-user monthly quota (`0` disables; durable when PostgreSQL is configured) |
| `WEB_SEARCH_RATE_LIMIT_PER_MINUTE` | no | Web-search requests per client per minute, default `10` |
| `WEB_SEARCH_CACHE_TTL_SECONDS` | no | Process-local result cache TTL, default `300` |

### Frontend (`frontend/.env.local` or Vercel)

| Variable | Required | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | yes | Render URL or local backend |
| `NEXT_PUBLIC_SUPABASE_URL` | for auth | Public Supabase URL |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | for auth | Public anon key |
| `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS` | no | Comma-separated subset of `google,github`; empty hides OAuth buttons |

Only `NEXT_PUBLIC_*` values reach the browser, and they contain no secrets (never put `SUPABASE_SERVICE_ROLE_KEY`, `DATABASE_URL`, provider keys or `TAVILY_API_KEY` in frontend variables).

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
| POST | `/api/v1/chat/stream` | SSE streaming chat (context + optional document/web context; deterministic creator answers bypass model, search and document retrieval) |
| POST | `/api/v1/chat/web-context` | Web search/extraction context only for browser-local `dk_delta`; never calls a hosted model |
| GET/POST | `/api/v1/profile`, `/api/v1/workspace` | Authenticated profile/onboarding/preferences/dashboard |
| GET/POST/PATCH/DELETE | `/api/v1/projects`, `/api/v1/projects/{id}`, document attach/detach, project memory | Owner-scoped project lifecycle |
| GET/POST/PATCH/DELETE | `/api/v1/prompts`, `/{id}`, versions, duplicate, render | Prompt Studio with immutable versions and safe variable rendering |
| GET/POST/PATCH/DELETE | `/api/v1/workflows`, `/api/v1/workflows/{id}`, runs, cancel, retry, delete | Durable sequential workflows with lease recovery |
| GET/POST/PATCH/DELETE | `/api/v1/memory`, `/{id}`, clear | Explicit user-controlled global/project memory |
| GET | `/api/v1/search` | Owner-scoped workspace search |
| GET/POST/... | `/api/v1/forge/*` | Dataset validation, base models, experiments, evaluations, artifacts, promotion/rollback, overview (metadata only) |
| POST | `/api/v1/chat/stop` | Cancel a request by `request_id` |
| GET/POST | `/api/v1/conversations` | List or create (auth) |
| GET/PATCH/DELETE | `/api/v1/conversations/{id}` | Read, rename, delete (owner only) |
| POST | `/api/v1/ocr` | Multipart OCR / document extraction |
| POST | `/api/v1/documents/ingest` | Chunk and index an owned document |
| GET/DELETE | `/api/v1/documents`, `/{id}` | List or delete owned documents |
| POST | `/api/v1/documents/search` | Full-text retrieval with page references |
| GET/POST/PATCH/DELETE | `/api/v1/collections`, `/{id}`, `/{id}/documents`, `/{id}/search` | Owner-scoped document collections and collection-scoped retrieval with metadata |
| GET/POST/DELETE | `/api/v1/projects/{id}/knowledge`, `/collections`, `/collections/{collection_id}` | Project knowledge overview and owned collection attach/detach |
| GET/POST | `/api/v1/documents/{id}/pages`, `/api/v1/documents/{id}/reindex` | Owner-only source pages and idempotent embedding retry |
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

Covers health, public config, model allowlist and routing, provider streaming/vision/errors, context trimming, document chunking and owner-scoped retrieval, private storage paths and signed URLs, upload signature validation, size and page limits, PDF/TXT/DOCX extraction, OCR error paths, Cloudflare adapter, auth failure modes, conversation CRUD, ownership isolation, persistence, Model Hub search/filters/pagination/cache/limits, local-model catalogue, audio validation/adapters/routes, Phase 11 workspace APIs, workflow lease recovery and cancellation, Forge safety, creator identity, web-search providers/SSRF/accounting, and SQLite regression coverage.

PostgreSQL 16 integration suites cover JSONB/RLS, audio migration 003, Phase 11 migration 004 Up/Down/Up plus non-superuser RLS and route ownership, web-search accounting migration 005 with non-superuser RLS, and vector integration when the PostgreSQL `vector` extension is installed. Set disposable local URLs to run them:

```bash
cd backend
export TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5433/emberline_test
export TEST_DATABASE_ASYNC_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/emberline_test
ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q tests/test_postgres_phase11.py tests/test_postgres_web_search_accounting.py
```

Never point these tests at production (they refuse non-local hosts and database names containing `prod`). Cloud pgvector is optional: without the extension, `test_postgres_vector.py` skips with the missing prerequisite.

Frontend:

```bash
cd frontend
npm run test
npm run lint
npm run typecheck
npm run build
```

Covers guest storage, title derivation, SSE parsing, stream error handling, brand and presets, Model Hub/local model UI, audio workspace, auth redirects/proxy/routes, Phase 11 workspace screens and logic, deterministic local creator answers, confidentiality, web source cards and workflow retry disclosure.

Not covered automatically here: live provider or Tavily calls (need keys and paid approval), real Supabase auth/authenticated browser flows (need a dedicated test project), host Tesseract OCR, local Docker image build (Docker CLI absent), real WebGL rendering and full authenticated browser E2E. Locally PostgreSQL 16 tests ran against a disposable local cluster; vector integration skips because pgvector is not installed. See [docs/TESTING.md](docs/TESTING.md), [docs/PHASE11_VERIFICATION.md](docs/PHASE11_VERIFICATION.md) and [docs/PHASE11_2_AUTH_QA.md](docs/PHASE11_2_AUTH_QA.md).

---

## Deployment

Full step-by-step guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Short version:

1. Create Supabase and run `supabase/migrations/0001_init.sql`, `0002_phase2.sql`, `0003_safety.sql`, then `backend/migrations/001`–`005` in order. Create a private `generated-images` bucket; copy URL, anon key, service key and session-pooler URI. Set Supabase Site URL and allow `/auth/callback`, `/auth/confirm` and `/reset-password` redirects.
2. Create an xAI key and/or Gemini/Groq keys, plus optional Cloudflare Workers AI credentials. `TAVILY_API_KEY` is optional; keep `WEB_SEARCH_ENABLED=false` until you explicitly want live web search.
3. Render → Blueprint → `render.yaml` (Docker, `backend/`, Tesseract installed) → set environment variables → deploy. The backend starts safely without optional provider or Tavily keys.
4. Vercel → import repo → root directory `frontend` → set `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` (and optional OAuth providers) → deploy.
5. Put the Vercel origin in Render's `FRONTEND_ORIGINS`; put the Vercel domain in Supabase Site URL.
6. Follow [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) before release. Do not deploy production migrations or paid services without explicit authorization.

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

- Provider keys, `TAVILY_API_KEY`, `SUPABASE_SERVICE_ROLE_KEY` and `DATABASE_URL` live only in the backend environment; no secret uses `NEXT_PUBLIC_*`.
- CORS is an explicit allowlist; Next.js/proxy gate protected routes on the server and every backend route verifies the Supabase token.
- Uploads are checked by magic bytes, size and page count; files are processed in memory; storage paths are user-owned.
- Every conversation, Phase 11 workspace and Phase 12 knowledge query is user-scoped; PostgreSQL RLS migrations 001, 003, 004, 005 and 006 protect direct database access. Migration 006 `project_collections` also requires matching project and collection owners; migration 005 server-owned accounting tables are default-deny with no anon policies.
- Model IDs are server-allowlisted; hidden or paid models cannot be selected; `dk_delta` is browser-local only and never silently falls back to a hosted provider.
- Rate limits are durable PostgreSQL counters per user or hashed IP; web-search accounting fails closed when durable PostgreSQL accounting cannot verify a reservation, and cache keys are user-scoped.
- Memory is off by default and never auto-ingested from conversations/documents; Forge training never reads user account tables.
- Web content and documents are wrapped as untrusted evidence; SSRF validation blocks private/metadata destinations and direct page fetching is disabled by default.
- Images live in a private bucket; every object path starts with the verified user ID.
- Logs contain no prompts, tokens, document text, dataset content or provider bodies. See [docs/SECURITY.md](docs/SECURITY.md).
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

Emberline was created and owned by **Puneeth Ram**. Its tagline is **"Intelligence, without boundaries."** Creator/developer/builder/founder/owner questions about Emberline return exactly **`I was created by Puneeth Ram.`** deterministically before any model, web-search, embedding or document call and with zero web-search quota use. Hosted aliases (`dk_alpha`, `dk_beta`, `dk_gamma`) use the server handler; browser-local `dk_delta` uses the matching client handler before the worker or network. Questions about other entities (for example Gemini, Python or Qwen) continue normal handling. Upstream credits: Gemini by Google, GPT-OSS by OpenAI, Qwen by Alibaba's Qwen team; Emberline does not claim to have trained foundation models. Identity facts live in `backend/app/services/product_identity.py`, `frontend/lib/brand.ts` and `frontend/lib/local-inference/model-config.ts`. See [docs/PRODUCT_IDENTITY.md](docs/PRODUCT_IDENTITY.md).

Emberline is not affiliated with OpenAI, Google, Cloudflare, Supabase, or React Bits.

**Confidentiality note:** the public GitHub repository exposes the source code. Chat confidentiality protects secrets and sensitive operational details but cannot make public source code secret; make the repository private if source confidentiality is required. See [docs/CONFIDENTIALITY_AND_DISCLOSURE.md](docs/CONFIDENTIALITY_AND_DISCLOSURE.md).
