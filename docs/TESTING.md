# Testing and verification

Tests are split into deterministic unit/API tests and live checks that need credentials or external services. Never treat a mocked test as evidence that a real provider, RLS policy or deployment works.

## Backend

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate        # Windows, or: source .venv/bin/activate
pip install -r requirements.txt
pytest -q
```

Coverage:

| Area | File |
| --- | --- |
| Health, config, model catalog | `tests/test_health.py`, `tests/test_router.py` |
| xAI streaming, vision, errors, health | `tests/test_xai.py` |
| Gemini/Groq streaming and error mapping | `tests/test_provider_regression.py` |
| Hugging Face mapping, discovery, streaming, errors | `tests/test_huggingface.py` |
| Model Hub search, filters, pagination, detail, cache, outages, limits | `tests/test_model_hub.py` |
| Model lifecycle, activation, inference records, readiness | `tests/test_phase5_activation.py` |
| Browser-local ONNX catalogue, compatibility, revisions, artifacts | `tests/test_local_catalogue.py` |
| SSE chat, stop, persistence | `tests/test_chat.py`, `tests/test_streaming.py` |
| Context trimming and notice | `tests/test_context.py` |
| Upload signatures, limits, PDF/TXT/DOCX, OCR errors | `tests/test_ocr.py`, `tests/test_upload.py` |
| Document chunking, retrieval, ownership | `tests/test_document_index.py` |
| Private storage paths and signed URLs | `tests/test_storage.py` |
| Image adapter and quota mapping | `tests/test_images.py` |
| Auth and conversation isolation | `tests/test_auth.py`, `tests/test_conversations.py` |
| Audio validation, adapters, routing, routes, rate limits, ownership | `tests/test_audio.py` |
| Audio upload ASGI body guard, streaming limits, disconnects, temp-file cleanup | `tests/test_audio_ingress.py` |
| Audio API auth, validation, provider errors, timeouts, cancellation/lease release | `tests/test_audio_api.py` |
| PostgreSQL audio migration 003, schema, RLS, two-user isolation, ownership, cascade deletion | `tests/test_postgres_audio.py` |
| PostgreSQL Phase 11 migration 004 Up/Down/Up, 14 tables, non-superuser RLS, cross-parent denial, route ownership, account deletion cascade | `tests/test_postgres_phase11.py` |
| PostgreSQL web-search accounting migration 005 Up/Down/Up, non-superuser RLS default-deny, concurrent reservations, settlement/rollback, UNKNOWN reconciliation | `tests/test_postgres_web_search_accounting.py` |
| PostgreSQL pgvector integration (requires the `vector` extension; skips cleanly when absent) | `tests/test_postgres_vector.py` |

The suite uses `httpx.MockTransport` for provider HTTP. SQLite covers general database semantics. The PostgreSQL suites (`test_postgres_jsonb.py`, `test_postgres_audio.py`, `test_postgres_phase11.py`, `test_postgres_web_search_accounting.py`) run when `TEST_DATABASE_URL` / `TEST_DATABASE_ASYNC_URL` point at a disposable local PostgreSQL 16 database (CI provides disposable service containers), and skip cleanly otherwise. They test real PostgreSQL migrations, RLS with non-superuser roles, concurrency and ownership; they do not test real Supabase tokens or live model responses. `test_postgres_vector.py` requires an isolated `initdb`/`pg_ctl` and the PostgreSQL `vector` extension; it skips with a clear reason when the extension is not installed.

### Real OCR

The suite includes PDF text extraction. To test real Tesseract OCR you need the binary on the host (the Docker image includes it):

```bash
tesseract --version
python - <<'PY'
from PIL import Image, ImageDraw
img = Image.new("RGB", (600, 200), "white")
ImageDraw.Draw(img).text((20, 60), "Emberline OCR test", fill="black")
img.save("/tmp/ocr-fixture.png")
PY
```

Then upload `/tmp/ocr-fixture.png` to `POST /api/v1/ocr` with the frontend Document reader, or with `curl -F "file=@/tmp/ocr-fixture.png" http://127.0.0.1:8000/api/v1/ocr`.

## Frontend

```bash
cd frontend
npm run lint
npm run typecheck
npm run test -- --run
npm run build
```

Unit tests cover guest storage, brand data, SSE parsing, Model Hub formatting and query parameters, saved models, model cards, the detail panel and its loading/error states. Audio workspace tests in `tests/audio-workspace.test.tsx` cover file selection/preview, invalid-file rejection, transcription loading/error/retry, transcript editing and explicit chat confirmation, history deletion, microphone permission denial, TTS playback/error/retry and the `/audio` workspace shell in jsdom with mocked fetch. They do not cover WebGL rendering, real microphone hardware, real browser layout or mobile viewports. The stylesheet is checked by lint, typecheck and the production build, not by a layout test.

## Viewport checks

Use a real browser at these sizes and check: no horizontal overflow, no overlapping controls, focus visible, images load, no console errors, no failed critical requests.

| Width × Height | Target |
| --- | --- |
| 1440 × 900 | Desktop |
| 1366 × 768 | Laptop |
| 1024 × 768 | Small laptop / tablet landscape |
| 768 × 1024 | Tablet portrait |
| 390 × 844 | Phone |
| 375 × 812 | Small phone |

## Two-user Supabase isolation

Requires a real Supabase project and two confirmed accounts.

1. Apply all migrations in order: baseline `0001_init.sql`, `0002_phase2.sql`, `0003_safety.sql`, then `backend/migrations/001` through `005`.
2. Sign in as User A in one browser profile and User B in another.
3. Create a conversation, upload a document and generate an image as A.
4. Copy their IDs.
5. As B, call the API with B's token:
   - `GET /api/v1/conversations/{A_ID}` must return 404.
   - `PATCH/DELETE` the same ID must return 404.
   - `DELETE /api/v1/images/{A_IMAGE_ID}` must return 404.
   - `POST /api/v1/documents/search` with A's document ID must return no hits.
   - The signed Storage URL must not be usable with B's session; RLS on `storage.objects` blocks direct listing.
6. Query the tables directly with the anon key and B's token: A's rows must be invisible.

Record the status codes. A mocked token test does not establish this.

## Docker

```bash
docker build -t emberline-api backend
docker run --rm -p 8000:8000 -e ALLOW_GUEST=true emberline-api
curl -fsS http://127.0.0.1:8000/health/live
docker run --rm emberline-api tesseract --version
```

If Docker is not installed, the build and in-image Tesseract check remain unverified; report that honestly.

## Live provider check

Needs real keys. For each provider:

1. Set its key and model.
2. Restart the backend.
3. `GET /api/v1/health/providers?refresh=true` must show `available: true`.
4. Send a text message; `meta` must name that provider and model.
5. Select a vision model, attach a real image, and confirm the answer describes it.
6. Press Stop mid-stream and confirm the upstream connection closes (provider dashboard usage stops growing).
7. Force a bad key or a 429 and confirm the UI shows a safe error, not raw provider data.

## Model Hub live metadata check

The automated Hub tests mock HTTP. To check real discovery without enabling inference or downloading weights:

```bash
curl -s "http://127.0.0.1:8000/api/v1/models/discover?q=llama&task=text-generation&sort=likes&limit=5"
curl -s "http://127.0.0.1:8000/api/v1/models/discover/meta-llama/Llama-3.1-8B-Instruct"
```

Confirm real IDs, non-invented counts, a working `next_cursor` when more results exist, and that the detail response includes provider metadata or an explicit absence. Then confirm:

1. `GET /api/v1/models` is unchanged by the discovery call and lists only executable models.
2. A `HOSTED READY` model is not executable until it is added to `HF_HOSTED_ALLOWED_MODELS`.
3. A bad identifier (`../etc/passwd`, a URL, `org`) returns `400`.
4. A rapid burst eventually returns `429` with a retry hint.
5. Stopping the backend's network access shows a discovery error, while chat and the model selector still load.

Record the label counts from the pages you actually read as a sample, not as the size of the whole Hub. Metadata presence is not inference verification.

## Browser-local model check

The local catalogue tests mock HTTP. To check real discovery without downloading weights:

```bash
curl -s "http://127.0.0.1:8000/api/v1/local-models?sort=downloads&limit=5"
curl -s "http://127.0.0.1:8000/api/v1/local-models/org/model"
```

Confirm that only repositories with ONNX weights appear, that `installable` is true only for `LOCAL_READY` models with a 40-character SHA, and that no weight file is fetched by these calls. Then confirm in the browser:

1. `/models/local` shows the hardware panel and states that estimates are approximate.
2. WebGPU is reported unavailable when `navigator.gpu.requestAdapter()` returns null.
3. A model whose estimated size exceeds the conservative budget cannot be installed.
4. Installing a model shows progress and pins the exact revision.
5. Cancelling an install leaves no installed record.
6. Removing a model clears only its cache entries.
7. A local chat request never reaches `/api/v1/chat`.

No model weights are downloaded by automated tests.

## Hosted inference verification

The automated tests use mocks and make no paid request. An operator may run one explicit check after approving the possible charge:

```bash
cd backend
python scripts/verify_hosted_model.py --model org/model --confirm-paid-request
```

The model must already be configured and allowlisted. The script does not retry. It prints the provider, timestamp, status, response status and duration, but never the prompt, answer or token. Set `HF_INFERENCE_VERIFICATION_FILE` to persist the record; the Model Hub detail view then shows `INFERENCE_VERIFIED`. A failed check stays failed and must not be reported as inference-verified.

Never put this command in CI, startup, discovery or a frontend route.

## CI

`.github/workflows/ci.yml` defines eight required jobs: `backend`, `frontend`, `training`, `docker`, `postgres-jsonb`, `postgres-audio`, `postgres-phase11` and `postgres-web-search-accounting`. The backend job runs the backend test suite and dependency audit; frontend runs lint, typecheck, tests, production build and audit; training runs the isolated Forge tooling/safety tests; docker builds the backend image and runs the container health check and `tesseract --version`; the four PostgreSQL 16 service jobs run the JSONB/RLS, audio migration 003, Phase 11 migration 004 (+ RLS/ownership), and web-search accounting migration 005 (+ non-superuser RLS) suites. CI receives no provider or Tavily keys and cannot prove live inference or live Supabase auth. The remote workflow passed all 8 jobs on baseline HEAD `f624c4a`; release-closure commits `4e1621e`..`82a776f` are local and not pushed, so a fresh 8-job CI run is required after authorized push.

## Chat model evaluation harness (Phase 10.4)

The versioned dataset is `backend/evaluations/chat_models_v1.jsonl`. It covers factual questions, multi-step reasoning, long-context extraction, long-document summarization, code understanding, instruction following, data interpretation, technical explanation, multilingual input and insufficient-information honesty.

```bash
cd backend
python scripts/evaluate_chat_models.py --mode offline   # payload/context/routing checks, no network
python scripts/evaluate_chat_models.py --mode mocked    # MockTransport provider parsing checks, no network
```

Offline and mocked modes never measure or claim model answer accuracy. Live mode is manual only, never runs in CI and requires explicit confirmation because provider calls may incur charges:

```bash
cd backend
python scripts/evaluate_chat_models.py --mode live --confirm-live \
  --models dk_alpha,dk_beta,dk_gamma \
  --cases factual-001,long-context-001 \
  --report evaluations/reports/live.json
```

Live mode uses only providers with keys configured in that process, skips browser-local `dk_delta` because it cannot execute in the server CLI, records model/version/request metadata and response checks, and does not store API secrets or input prompts. Verification methods are deterministic heuristics; review outputs manually before making any quality claim.

## Phase 11 tests

Commands run on 2026-12-17 (Phase 11.2 pre-merge):

```bash
cd backend && python -m pytest --disable-warnings    # 487 passed, 18 skipped
cd training && python -m pytest -q                  # 10 passed
cd frontend && npx vitest run                       # 15 files, 175 tests passed
cd frontend && npm run lint                         # exit 0
cd frontend && npm run typecheck                    # exit 0
cd frontend && npm run build                        # exit 0
```

Phase 11.2 additions (`backend/tests/test_phase11_workflow_recovery.py`, 5 tests): concurrent lease claim (only one winner), live heartbeat renewal preventing recovery, expired-lease recovery that marks `interrupted` while preserving completed steps, ownership rejection for get/retry/cancel/delete, atomic single-winner duplicate retry, retry resuming only unfinished steps without repeating completed provider calls (including failed-run retry), configurable retention purge excluding active runs, user-scoped and all-user purge, individual terminal run deletion and active-run delete refusal, maintenance pass (`recover_stale_runs` + `purge_expired_runs`), and account deletion removing workflow inputs/steps/runs while keeping another user's data. `test_phase11.py` also asserts promoted and rolled-back Forge artifacts stay `runtime_verified: false`.

Phase 11.2 local gaps: the 18 backend skips are 15 existing PostgreSQL/embedding skips plus 3 `test_postgres_phase11.py` tests (requires `TEST_DATABASE_URL`). Docker is absent locally, so the updated migration 004 and PostgreSQL Phase 11 tests have not been executed locally; CI `postgres-phase11` and `docker` must run on the Phase 11.2 commit. Live Supabase auth and authenticated browser QA are blocked without a dedicated test project; see `docs/PHASE11_2_AUTH_QA.md`. No authenticated screenshots were captured.

Commands run on 2026-12-17 (Phase 11.1 audit):

```bash
cd backend && python -m pytest --disable-warnings    # 482 passed, 18 skipped
cd training && python -m pytest -q                  # 10 passed
cd frontend && npx vitest run                       # 15 files, 175 tests passed
cd frontend && npm run lint                         # exit 0
cd frontend && npm run typecheck                    # exit 0
cd frontend && npm run build                        # exit 0
```

The 18 backend skips include 15 existing PostgreSQL/embedding skips and 3 Phase 11 PostgreSQL tests (`test_postgres_phase11.py`) that require `TEST_DATABASE_URL`.

Phase 11.1 audit tests:

- `backend/tests/test_phase11_integrity.py` (5 tests): safe/unsafe artifact URI allowlist, lineage derived only from owned completed experiment and matching evaluation, blocked promotion for incomplete lineage, evaluation base/curated identity validation, per-user experiment `run_id` uniqueness, dataset `content_hash` equals entries hash and PII findings visible, training/base model registry match.
- `backend/tests/test_phase11.py` additions: DB-only cross-worker cancel flag simulation and explicit workflow model requirement.
- `backend/tests/test_postgres_phase11.py` (3 tests, skipped without `TEST_DATABASE_URL`): real migration Up schema/RLS/columns/index, idempotent re-Up, Down and recovery; non-superuser `rls_tester` two-user allowed/denied CRUD and cross-parent inserts on all 14 tables; real FastAPI route ownership on PostgreSQL for projects/documents, prompts, memory, workflows, dataset, experiment, evaluation and artifact.
- `training/tests/test_forge_safety.py` (3 tests): run_id/path traversal guards, live-evaluate registry/adapter checks before library imports, CLI path containment and local artifact registration.
- `frontend/tests/phase11-auth-routes.test.ts` (8 tests): OTP type allowlist rejection before Supabase, recovery redirect, PKCE exchange, hostile `next` fallback, verify errors.

Phase 11 backend coverage (`backend/tests/test_phase11.py`, 12 tests): profile/onboarding/preferences/dashboard, project lifecycle and archive/restore, project delete keeps conversations detached, document ownership and attach/detach, project context/document/memory isolation and memory preference, prompt CRUD/versions/render safety/duplicate/ownership, workflow validation (invalid dependency, 9-step rejection), fake-router execution/output mapping, provider failure, cooperative cancellation, memory CRUD/clear/ownership, search isolation, dataset validation (licence/source/roles/PII/dedup/splits), dataset save/version/export/delete ownership, base-model registry and curated identity protection, experiment registration validation, evaluation regression flags and promotion eligibility, artifact promotion gate, explicit confirmation, promotion/rollback and ownership, overview counts, static migration/RLS/Down checks, and account export format v4 including workflows/runs/steps and Forge metadata.

Frontend Phase 11 coverage (`frontend/tests/phase11-auth.test.tsx`, 13 tests; `phase11-proxy.test.ts`, 5 tests; `phase11-auth-routes.test.ts`, 8 tests): redirect allowlist rejections, protected route prefixes, non-disclosing auth error mapping, email/password validation, OAuth provider gating, unconfigured sign-in state, field validation before Supabase, sign-in success/error and safe fallback redirect, signed-out notice, proxy behavior with unconfigured/auth-unavailable/unauthenticated/authenticated sessions, guest `/chat` access and hostile `next` handling.

Training coverage (`training/tests/test_forge_tooling.py`, 7 tests; `training/tests/test_forge_safety.py`, 3 tests): pinned base-model registry and licence metadata, shipped config validation and unsafe overrides (method, ONNX export, revision, licence acceptance, output traversal, sequence length), hardware verdict cases, dataset preparation with hashed splits/redaction/cleanup and unlicensed rejection, benchmark structure/scoring/comparison, model-card sections and stable checksums, CLI `list-base-models`, `validate-config` and refusal of `launch-train`/`train_sft.py` without confirmation.

## Phase 11 final completion (2026-12-18)

These are the current results freshly rerun on 2026-12-18 on the release-closure tree; the Phase 11.1/11.2 snapshots above are historical.

```bash
# Backend full regression with disposable PostgreSQL 16.16 (local 127.0.0.1:5433)
cd backend
export TEST_DATABASE_URL="postgresql://postgres:postgres@127.0.0.1:5433/emberline_full"
export TEST_DATABASE_ASYNC_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/emberline_full"
ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q -rs
# 714 passed, 3 skipped, 2 warnings

cd ../training && PYTHONPATH=.:../backend python -m pytest -o addopts="" -q
# 10 passed

cd ../frontend
npm run lint       # exit 0 (0 errors, 8 pre-existing _input/_init test warnings)
npm run typecheck  # exit 0
npm run test -- --run  # 16 files, 191 tests passed
npm run build      # exit 0
```

PostgreSQL 16 suites against disposable local databases:

| Suite | Result |
| --- | --- |
| `tests/test_postgres_jsonb.py` | 6 passed |
| `tests/test_postgres_audio.py` | 6 passed |
| `tests/test_postgres_phase11.py` | 4 passed (migration 004 Up/Up/Down/Up, 14 tables, non-superuser RLS, cross-parent denial, route ownership, account deletion cascade across all Phase 11 tables) |
| `tests/test_postgres_web_search_accounting.py` | 10 passed (migration 005 Up/Up/Down/Up, non-superuser RLS default-deny, concurrent reservations, settlement/rollback, UNKNOWN reconciliation) |
| `tests/test_postgres_vector.py` | 2 skipped — local PostgreSQL has no pgvector `vector` extension |

The 3 skips in the full backend run are host Tesseract OCR (1) and pgvector prerequisites (2). The warnings are a PyMuPDF `fitz` deprecation warning and one `SAWarning` in the PostgreSQL route test where `workflow_steps` was already removed by DB cascade ordering before the ORM delete matched (route deletion succeeds and returns 204).

Final hardening verified locally: deterministic creator answers for all required variants on `dk_alpha`, `dk_beta`, `dk_gamma` (server) and `dk_delta` (browser-local) with zero provider/web/document/embedding calls and unchanged web quota; third-party provenance questions unaffected; migration 005 RLS tested with a real non-superuser role; account export format 4 includes workflows/runs/steps and Forge metadata; account deletion cascade tested through all Phase 11 tables; returning completed users redirect from `/onboarding` to `/home`; Memory starts disabled/loading; Library reports lexical/optional-semantic retrieval honestly; workflow retry wording discloses non-exactly-once external execution.

Still blocked/unverified locally: authenticated browser QA and live Supabase auth (no dedicated test-project credentials/disposable confirmed user/inbox); Docker image build (Docker CLI absent; remote CI `docker` passed on `f624c4a` only); live Tavily/provider calls; live Vercel/Render/Supabase production inspection and production migration application; pgvector integration when extension is unavailable. GitHub Actions run `50241441594` passed all 8 jobs on baseline HEAD `f624c4a`. The release-closure commits are local on `phase-10-multimodal-runtime` (including merge `82a776f`) and are not pushed; authorized push and a fresh 8/8 CI run are still required. See `docs/PHASE11_VERIFICATION.md`, `docs/RELEASE_CHECKLIST.md` and `PHASE_11_FINAL_REPORT.md`.

Not covered locally at the Phase 11.1 audit snapshot (historical; see the Phase 11 final completion section below for current results):

- Real Supabase sign-in, email confirmation, password reset, OAuth callback and session refresh (no Supabase public credentials set).
- Real PostgreSQL migration/RLS execution (no `psql` or Docker here); the 18 skipped tests include all PostgreSQL suites. Run them with `TEST_DATABASE_URL` in CI (`postgres-phase11` job) or a disposable PostgreSQL instance.
- Docker image build (Docker absent).
- Unsloth training and live GPU evaluation (no CUDA GPU, Python 3.14 host, training libraries not installed).
- Real-browser visual QA of authenticated workspace screens (onboarding, dashboard, projects, Prompt Studio, Workflow Studio, Memory, Library, Forge) and their modals; Chrome 159 checks covered auth forms, unconfigured protected states and guest chat only.
