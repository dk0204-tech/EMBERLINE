# Emberline Phase 11 Report

Date: 2026-12-16. Branch: `phase-10-multimodal-runtime`. No push or deploy was performed.

## A. Repository baseline

- Status: **COMPLETE** (baseline identified).
- Phase 11 started from clean baseline `687b07e` (`Correct Groq reasoning and image budgets`) on branch `phase-10-multimodal-runtime`.
- During the session, commit `4362962` (`Add workspace, auth, and Model Forge features`, author DK) was created outside this assistant's actions. It contains the first 72 Phase 11 files (59 added, 13 modified). The remaining Phase 11 frontend workspace screens, tests, documentation, environment example update and this report are uncommitted working-tree changes. Nothing was pushed or deployed.
- Existing Phase 1–10.4.1 work, the four curated `dk_*` identities, unified runtime, provider adapters, Supabase auth and existing RLS were preserved. No second authentication system was added and no `dk_*` model was replaced.

## B. Authentication architecture

- Status: **PARTIALLY COMPLETE** (implemented and unit-tested; live Supabase flow not verified).
- Supabase Auth remains the single identity provider:
  - Browser client: `frontend/lib/supabase.ts`.
  - Cookie-based SSR client using the public anon key only: `frontend/lib/supabase/server.ts`.
  - Next.js 16 proxy: `frontend/proxy.ts` refreshes cookies, redirects unauthenticated visitors away from protected routes to `/sign-in?next=...`, and sends signed-in users away from `/sign-in` and `/sign-up`.
  - Server page gate: `ProtectedPage` calls `getServerUser()` on each protected page and redirects when unauthenticated.
  - Backend routes verify the Supabase access token again with `user_required`.
- Protected routes: `/home`, `/projects`, `/projects/[id]`, `/prompts`, `/workflows`, `/memory`, `/library`, `/account`, `/forge`, `/onboarding`. `/chat` remains guest-accessible.
- Post-auth redirects pass through the allowlist in `frontend/lib/auth/redirect.ts` (absolute, protocol-relative, backslash, control-character, credential-bearing and unknown-prefix URLs are rejected).
- OAuth buttons render only for providers in `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS` (subset of `google`, `github`). The variable is empty by default, so no OAuth button is shown.
- With empty Supabase public env vars, sign-in/sign-up pages and protected pages show an explicit "Authentication is not configured" state. Nothing is faked.
- No service-role key is present in browser code.

## C. Sign-in and sign-up implementation

- Status: **PARTIALLY COMPLETE** (real forms implemented; component-tested; live Supabase sign-in/sign-up not run).
- Pages: `/sign-in`, `/sign-up` under `frontend/app/(auth)/` with shared `AuthShell` and `AuthBits`.
- Features: email/password sign-in, account creation with optional display name, show/hide password, inline validation, friendly non-disclosing error messages, loading states, signed-out notice, safe `next` redirect, configured-only OAuth, explicit not-configured state.
- Sign-up handles both confirmed-session and email-confirmation-required responses from Supabase.
- Tests verify validation before Supabase calls, real `signIn` result handling, failure display, safe redirect fallback, OAuth gating and the unconfigured state.

## D. Password recovery and email verification

- Status: **PARTIALLY COMPLETE** (implemented and routed; live email delivery/link exchange not verified).
- Pages: `/forgot-password`, `/reset-password`, `/verify-email`; `RecoveryForms.tsx`.
- Route handlers:
  - `GET /auth/callback` exchanges PKCE code for a session, validates `next` and redirects safely.
  - `GET /auth/confirm` verifies email OTP tokens, then redirects safely.
  - `POST /auth/sign-out` signs out server-side and redirects to `/sign-in?signed_out=1`.
- `useAuth` adds send-password-reset, update-password, resend-verification and session-refresh helpers on top of existing Supabase Auth.
- Live password-reset and confirmation emails were not sent or verified locally.

## E. Session and security handling

- Status: **PARTIALLY COMPLETE** (server-side gates and tests exist; live session/RLS verification blocked).
- Proxy refresh plus per-page server verification plus backend token verification give three checks.
- Proxy treats Supabase lookup failures as unauthenticated (no access granted).
- Auth errors map to safe messages; unknown internal errors return a generic message.
- The proxy test covers unconfigured mode, unauthenticated protected routes, guest `/chat`, signed-in users on auth pages with hostile `next`, and lookup failure denial.
- Live Supabase session persistence, cookie refresh, OAuth callback and email link exchange were not run because local Supabase env vars were empty.
- Full detail is in section U and `docs/SECURITY.md`.

## F. Onboarding

- Status: **PARTIALLY COMPLETE** (backend API tested; UI built and renders in local server check, but no browser interaction test or live-session test).
- Backend: `onboarding_completed` on profile, profile/workspace/preferences update, onboarding completion in `PATCH /api/v1/profile`; defaults for new profiles (`fresh` profile/workspace name, memory off, balanced response mode).
- UI: `OnboardingFlow` at `/onboarding` collects workspace identity, preferences and optional first project, with skip/complete paths.
- Backend test covers default state, profile/workspace/preferences update, invalid default model rejection and dashboard after completion.

## G. Personalized dashboard

- Status: **PARTIALLY COMPLETE** (backend counts tested; UI renders in local server check; no browser visual/interaction QA).
- Backend: `GET /api/v1/dashboard` returns greeting name, workspace name, counts for owned projects/conversations/prompts/workflows/memory/datasets/artifacts, usage totals, Forge status and `training_environment: external_gpu_required`.
- UI: `HomeDashboard` at `/home` shows workspace summary, quick actions, recent items, projects, Forge readiness and onboarding entry.
- The dashboard uses real API data and empty states; no fake metrics are generated.

## H. Project workspace

- Status: **PARTIALLY COMPLETE** (backend CRUD/isolation/context tested; UI renders; PostgreSQL RLS not run).
- Backend: `/api/v1/projects` CRUD, archive/restore filter, project instructions, optional preferred model, document attach/detach, project memory, conversation association via `project_id`.
- Deleting a project detaches conversations (`project_id = NULL`), removes project-document links and project-scoped memory, and keeps conversations, documents and global memory.
- Chat context resolution (`services/project_context.py`) requires an owned project, verifies conversation-project consistency, rejects foreign/cross-project documents, and injects only that project's instructions, documents and memory (when memory is enabled).
- UI: `/projects` list/grid with create/edit/archive/delete; `/projects/[id]` detail view with conversations, documents and project memory.
- Backend tests cover lifecycle, ownership rejection by a second user, document attach/detach ownership, conversation survival after project delete and context isolation.

## I. Prompt Studio

- Status: **PARTIALLY COMPLETE** (backend tested; UI renders; no browser interaction QA).
- Backend: `/api/v1/prompts` CRUD, search/category filter, favorite toggle, duplicate, version snapshots, restore-to-new-version, `render` endpoint with `rendered`, `used_variables`, `missing_variables`, `unknown_variables`.
- Rendering substitutes only supplied `{{variable}}` values; missing variables remain visible and other template expressions are never evaluated as code.
- UI: `PromptStudio` at `/prompts` with create/edit/delete, variable editor, live render preview, version history/restore, duplicate, and explicit "Run in chat" using the existing `streamChat` client (with model, mode, length and document selection).
- Backend tests cover version increments, restore, duplicate, filtering, render safety and cross-user rejection.

## J. Workflow Studio

- Status: **PARTIALLY COMPLETE** (backend execution/failure/cancel tested with a fake router; real provider workflow runs and browser UI interaction not verified).
- Backend: `/api/v1/workflows` CRUD with templates and max 8 steps; `/api/v1/workflow-runs` start/status/list/cancel.
- `validate_steps` rejects empty or >8 steps and rejects `input_from` that does not reference an earlier step. There are no loops, shell commands, browser tools or paid tools.
- Execution runs steps sequentially through the existing `ModelRouter` providers, persists step input/output/resolved model/error, continues from the previous step output unless `input_from` is specified, and records real failures. Cancellation is cooperative via a persisted `cancel_requested` flag and in-process event.
- UI: `WorkflowStudio` at `/workflows` supports templates, step editing with model/input mapping, explicit run, run polling, stop/cancel, and clear validation messages.
- Backend tests cover invalid dependency, 9-step rejection, successful two-step execution and output mapping, provider failure (failed step, pending later step), and cancellation.

## K. User-controlled memory

- Status: **PARTIALLY COMPLETE** (backend tested; UI renders; no browser interaction QA).
- Backend: `/api/v1/memory` list/create/update/delete, scope filter (`global`/`project`), project ownership check, clear all for global or a project, and preference toggle.
- Memory is off by default (`memory_enabled = false`). Users can turn it on/off, add/edit/delete entries, and clear scopes. Deleted memory is not injected into chat.
- Chat context includes global memory plus the active project's memory only when enabled; project memory never leaks into another project.
- UI: `MemoryWorkspace` at `/memory` with toggle, CRUD, scope badges and clear actions.
- Backend tests cover CRUD, missing/foreign project rejection, scope clear, ownership rejection and preference effects on chat context.

## L. Model Forge architecture

- Status: **PARTIALLY COMPLETE** (backend/API and UI implemented; backend APIs tested in SQLite; live PostgreSQL and browser UI not verified).
- Backend models/migration: `forge_datasets`, `forge_experiments`, `forge_evaluations`, `forge_artifacts` in migration `004_phase11_workspace.sql`, with RLS enabled.
- API `/api/v1/forge`:
  - `/overview` and `/base-models`.
  - Datasets: list/create/validate/get/delete/versions/export.
  - Experiments: list/register.
  - Evaluations: list/register (base/candidate category and overall comparison, regression flags, promotion eligibility).
  - Artifacts: list/get/register/promote/rollback, with model card and release history.
- Artifacts store metadata only: identity, version, kind, base model/revision, artifact URI, SHA-256 checksum, licence, lineage, model card, runtime flags and release state. No binary weights are stored in PostgreSQL or in Git.
- UI `/forge` (`ForgeWorkspace.tsx`) has tabs: overview, base models, datasets, experiments, evaluations, registry and releases. It includes dataset editing/validation/save/version/export/delete, experiment registration, evaluation registration, artifact registration with model card fields, promotion modal and rollback modal.
- Training tooling is isolated under `training/` and documented in `training/README.md`.

## M. Base-model research and licensing

- Status: **COMPLETE** (dated research snapshot and machine-readable registry written; no training results claimed).
- Chosen candidate: `Qwen/Qwen3-4B-Instruct-2507`, revision `cdbee75f17c01a7cc42f958dc650907174af0554`, Apache-2.0.
- Alternatives recorded with pinned revisions and licences:
  - `Qwen/Qwen2.5-3B-Instruct`, revision `aa8e72537993ba99e69dfaafa59ed015b17504d1`, Qwen Research License (non-commercial restrictions).
  - `Qwen/Qwen2.5-0.5B-Instruct`, revision `7ae557604adf67be50417f59c2c2f167def9a775`, Apache-2.0.
  - `onnx-community/Qwen2.5-0.5B-Instruct`, Apache-2.0 inference export only; rejected as a training base.
- Licensing and research notes are in `docs/PHASE_11_BASE_MODEL_RESEARCH.md`. Verify licences again before any real training.

## N. Dataset Studio

- Status: **PARTIALLY COMPLETE** (validation/dedup/PII/split/version/export tested; UI renders; no live browser/PostgreSQL check).
- `services/forge_datasets.py` validates:
  - Non-empty dataset; object rows; required `messages`; allowed roles (`system`, `user`, `assistant`); non-empty content; message/entry limits.
  - Every conversation has user and assistant turns, ends with assistant, system only first, no consecutive assistant turns.
  - Known licence list/aliases or explicitly confirmed custom licence with URL; source required.
  - Exact duplicates and near-duplicate pairs by token Jaccard similarity (`>= 0.85`).
  - PII patterns (email, phone, SSN, credit card, IPv4), optional redaction before save/prepare.
  - Script mix estimate.
  - Deterministic group-aware train/validation/test splits; identical conversations stay together; split integrity check; small datasets warn and stay in train.
- API saves validated versioned datasets and supports new versions, JSONL export and delete. Contents are never logged.
- Backend tests cover unknown licence, missing source, invalid role, duplicates, PII findings/redaction, splits, versioning, export, ownership and delete.
- Training CLI shares the same pure validation helpers and writes split files plus manifest hashes.

## O. Unsloth integration

- Status: **BLOCKED** (isolated integration code exists; cannot install or verify on this laptop because there is no CUDA GPU and Python 3.14 is outside `>=3.10,<3.13`).
- `training/scripts/train_sft.py` contains guarded Unsloth + TRL SFT code: refusal without `--confirm-gpu-training`, hardware/config checks before importing training libraries, 4-bit model loading, LoRA/PEFT setup, SFTTrainer with real log callback, run record and real metrics only.
- `unsloth==2026.12.9` is pinned in `training/requirements/train.txt` and `training/pyproject.toml`. Training dependencies are not in backend requirements and were not installed.
- No model weights were downloaded, no GPU training was launched and no training progress or metrics were fabricated.

## P. Training configuration and actual training status

- Status: **BLOCKED** for actual training; configuration validation is complete and tested.
- Config: `training/configs/sft_qwen3_4b_qlora.json` — QLoRA SFT, 4-bit, LoRA r=16/alpha=32, 1 epoch, lr 2e-4, batch size 1, gradient accumulation 8, max sequence length 2048, gradient checkpointing, seed 42, explicit dataset licence acceptance, output inside `training/artifacts/`.
- `validate_config` rejects non-`qlora_sft` methods, unregistered base models, ONNX inference exports, unpinned/mismatched revisions, unaccepted licence, invalid sequence/LoRA/training ranges and output paths outside `training/artifacts/`.
- CLI checks passed: `list-base-models`, `validate-config`, and refusal of `launch-train` / `train_sft.py` without confirmation. `check-hardware` reports unsuitable on this laptop (no CUDA GPU, Python 3.14, missing libraries).
- First fine-tuned Emberline candidate: **not produced**. No training run exists.

## Q. Evaluation Lab

- Status: **PARTIALLY COMPLETE** (offline benchmark structure, scoring, comparison and regression flags tested; live model evaluation blocked by missing GPU/model environment).
- Versioned benchmark: `training/evaluations/benchmark_v1.jsonl` with 10 cases across 9 categories (instruction following, factual response quality, reasoning, code comprehension, structured output, summarization, long-context extraction, refusal correctness, formatting consistency).
- Offline mode validates benchmark structure only and reports `accuracy_measured: false`; no fake accuracy is shown.
- Scoring supports `non_empty`, `contains`, `exact`, `json_valid` and `refusal`.
- Comparison flags improvements, regressions (`>= 0.05` drop) and critical regressions (`>= 0.15` drop); `promotion_eligible` requires completed status, a real comparison and no critical regression.
- Live evaluation (`--live --confirm-live`) is explicit, GPU/local-model only, and not run here.
- Backend evaluation API also computes the same comparison and eligibility for registered evaluations.

## R. Model registry and lineage

- Status: **PARTIALLY COMPLETE** (API tested in SQLite; PostgreSQL migration/RLS not executed; actual training lineage not generated because no run exists).
- Forge artifact records include: identity (`emberline:<slug>` only), kind, version, base model/revision, artifact URI, SHA-256 checksum, licence + verification flag, lineage (base model/revision, training method, run ID, dataset hash/version, experiment link), model card, validation state, runtime/browser compatibility flags, evaluation link, release state and release history.
- Experiments record run ID, base model/revision, dataset hash, status, config, hardware, library versions and validation metrics from real recorded runs.
- Dataset save computes a content hash; new versions keep their own report/hash; experiments can reference a dataset and store its hash.
- Artifact registration validates checksum format (64 hex), non-empty URI, kind and identity; curated identities (`dk_alpha`, `dk_beta`, `dk_gamma`, `dk_delta`) are rejected as artifact identities.
- Rollback appends a new release-history action and sets state to `rolled_back`; it does not delete records.

## S. Model promotion and inference compatibility

- Status: **PARTIALLY COMPLETE** (promotion gate, confirmation and rollback tested; actual adapter runtime compatibility not verified without a real artifact/GPU).
- Promotion gate checks:
  1. Artifact valid: 64-char lowercase hex checksum, non-empty URI, `validation_state == "validated"`, allowed kind (`adapter`, `merged`, `quantized`, `onnx`, `gguf`).
  2. Licence verified.
  3. Lineage complete.
  4. Evaluation completed with a comparison and `promotion_eligible`.
  5. No critical regression flags.
  6. Inference format compatible.
  7. Model card has all required sections (`identity`, `base model`, `license`, `training method`, `evaluation`, `limitations`).
- Promotion requires explicit `confirm: true` and `approved_by`; incomplete gate returns 409, missing confirmation returns 400.
- `browser_compatible` is stored separately and defaults to false for a LoRA adapter; candidate artifacts are not presented as browser-ready or as automatic replacements for `dk_*`.
- Backend test verifies a missing model card blocks promotion, a complete artifact becomes `promoted`, rollback sets `rolled_back`, curated identities stay unchanged and a second user gets 404 for artifact operations.

## T. Visual QA results

- Status: **PARTIALLY COMPLETE** (production build succeeds; all new routes return HTTP 200 with the correct unconfigured-state HTML in the built app; no real-browser screenshot or visual review was performed).
- Built app served on `127.0.0.1:3100` with empty Supabase env vars and checked with HTTP requests:
  - `/`, `/chat`: 200.
  - `/sign-in`, `/sign-up`, `/forgot-password`, `/reset-password`, `/verify-email`: 200, correct page titles and explicit auth-unconfigured marker.
  - `/home`, `/onboarding`, `/projects`, `/prompts`, `/workflows`, `/memory`, `/library`, `/account`, `/forge`: 200, correct titles and explicit "This workspace needs authentication" marker.
- `frontend/app/phase11.css` provides the premium auth/workspace design (warm amber/ink palette, auth split composition, workspace shell, tabs, modal, tables, onboarding, reduced-motion rules).
- Not done: real-browser screenshots at desktop/mobile sizes, focus/keyboard review, visual inspection of authenticated states or loaded workspace data, and interaction click-through. A build/HTTP check does not prove the visual design looks right.
- Existing `docs/VISUAL_AUDIT.md` and `docs/screenshots/` were not updated with Phase 11 captures.

## U. Security and RLS testing

- Status: **PARTIALLY COMPLETE** (mocked two-user isolation, redirect/proxy tests and static RLS migration checks pass; live Supabase/PostgreSQL security tests are blocked locally).
- Passed:
  - Backend tests use two mock authenticated identities to verify ownership rejection (404) for projects, conversations in foreign projects, prompt operations, workflow reads/runs, memory edits/delete/clear, Forge datasets/artifacts, and search result scoping.
  - Project context tests reject foreign documents, cross-project document requests and conversation/project mismatches; memory and document scopes are isolated.
  - Sign-in/proxy tests verify allowlist redirects, hostile `next`, unconfigured auth state, guest `/chat` access, OAuth gating and denial on Supabase lookup errors.
  - Static migration test checks `004_phase11_workspace.sql` has Up/Down markers, enables RLS on all 14 new tables, creates policies and adds/removes `conversations.project_id`.
  - Dataset licence/source validation, PII handling and artifact identity/promotion checks are tested.
- Not run:
  - Real PostgreSQL migration application and RLS execution (`psql` and Docker absent locally). Existing PostgreSQL suites remain skipped (15 skipped total).
  - Real Supabase two-account isolation, token verification, Storage policy checks and OAuth callback.
  - Any live external provider workflow or GPU training security check.
- See `docs/SECURITY.md` for controls and known gaps.

## V. Exact files added, modified and deleted

- Status: **COMPLETE** (inventory below).
- No files were deleted.
- Commit `4362962` contains 72 files: 59 added, 13 modified.
  - Modified in commit (13): `backend/app/api/routes/account.py`, `backend/app/api/routes/chat.py`, `backend/app/api/routes/conversations.py`, `backend/app/database/models.py`, `backend/app/main.py`, `backend/app/schemas/chat.py`, `backend/app/schemas/conversation.py`, `backend/app/services/conversations.py`, `frontend/app/layout.tsx`, `frontend/components/chat/ChatWorkspace.tsx`, `frontend/hooks/useAuth.tsx`, `frontend/hooks/useChat.ts`, `frontend/lib/api.ts`.
  - Added in commit (backend, 17): `backend/app/api/routes/{forge,memory,profile,projects,prompts,search,workflows}.py`, `backend/app/schemas/phase11.py`, `backend/app/services/{forge,forge_base_models,forge_datasets,project_context,prompts,search,workflows,workspace}.py`, `backend/migrations/004_phase11_workspace.sql`.
  - Added in commit (frontend, 22): `frontend/app/(auth)/{forgot-password/page,layout,reset-password/page,sign-in/page,sign-up/page,verify-email/page}.tsx`, `frontend/app/auth/{callback/route,confirm/route,sign-out/route}.ts`, `frontend/app/phase11.css`, `frontend/components/auth/{AuthBits,AuthShell,RecoveryForms,SignInForm,SignUpForm}.tsx`, `frontend/lib/auth/{errors,oauth,redirect}.ts`, `frontend/lib/phase11-api.ts`, `frontend/lib/phase11.ts`, `frontend/lib/supabase/server.ts`, `frontend/proxy.ts`.
  - Added in commit (training, 20): `training/artifacts/.gitkeep`, `training/configs/base_models.json`, `training/configs/sft_qwen3_4b_qlora.json`, `training/datasets/manifests/.gitkeep`, `training/datasets/processed/.gitkeep`, `training/datasets/raw/.gitkeep`, `training/datasets/validated/.gitkeep`, `training/evaluations/benchmark_v1.jsonl`, `training/forge_kit/{__init__,config,datasets,evaluate,hardware,runs}.py`, `training/pyproject.toml`, `training/requirements/train.txt`, `training/reports/.gitkeep`, `training/scripts/{evaluate_candidate,forge,train_sft}.py`.
- Uncommitted working tree at report time:
  - Modified: `frontend/components/auth/SignInForm.tsx`, `frontend/components/chat/Sidebar.tsx`, `frontend/lib/phase11.ts`, `frontend/lib/supabase/server.ts`, `frontend/proxy.ts`, `training/pyproject.toml`, `frontend/.env.example`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/DEPLOYMENT.md`, `docs/TESTING.md`.
  - Added: `backend/tests/test_phase11.py`; `frontend/app/{account,forge,home,library,memory,onboarding,prompts,workflows}/page.tsx`; `frontend/app/projects/page.tsx`; `frontend/app/projects/[id]/page.tsx`; `frontend/components/forge/ForgeWorkspace.tsx`; `frontend/components/library/LibraryWorkspace.tsx`; `frontend/components/memory/MemoryWorkspace.tsx`; `frontend/components/projects/{ProjectsWorkspace,ProjectDetailView}.tsx`; `frontend/components/prompts/PromptStudio.tsx`; `frontend/components/workflows/WorkflowStudio.tsx`; `frontend/components/workspace/{AccountPanel,AppShell,HomeDashboard,OnboardingFlow,ProtectedPage}.tsx`; `frontend/lib/phase11-format.ts`; `frontend/tests/phase11-auth.test.tsx`; `frontend/tests/phase11-proxy.test.ts`; `training/tests/test_forge_tooling.py`; `training/README.md`; `docs/PHASE_11_BASE_MODEL_RESEARCH.md`; `EMBERLINE_PHASE_11_REPORT.md`.

## W. Dependencies and version changes

- Status: **COMPLETE** (change list).
- Frontend `package.json` and `package-lock.json`: no dependency version changes. Existing `@supabase/ssr ^0.5.2`, `@supabase/supabase-js ^2.45.4`, Next `^16.5.1`, React `^19.1.0`, Vitest `^4.1.12` were reused.
- Backend `requirements.txt`: no changes. No training library was added to the backend.
- Added isolated training metadata only: `training/pyproject.toml` (project metadata and optional `train` extras) and `training/requirements/train.txt` (candidate pins: `unsloth==2026.12.9`, `torch==2.7.0`, `transformers==4.57.6`, `trl==0.22.2`, `peft==0.18.0`, `datasets==3.6.0`, `accelerate==1.9.0`, `bitsandbytes==0.46.1`). These were not installed or executed here.
- `training/pyproject.toml` also sets `pythonpath = ["."]` for pytest.
- `frontend/.env.example` adds optional `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS` (empty by default).

## X. Exact backend/frontend/database test totals

- Status: **COMPLETE** for executed checks; database live totals not available.
- Backend: `cd backend && python -m pytest --disable-warnings` → **477 passed, 15 skipped, 1 warning in 30.74s** (existing 465 + 12 new Phase 11 tests). Skips are existing infrastructure-gated tests (PostgreSQL/other environment-dependent tests).
- Frontend: `cd frontend && npx vitest run` → **14 test files, 167 tests passed** (existing 149 + 18 new Phase 11 tests).
- Training tooling: `cd training && python -m pytest -q` → **7 passed, 1 warning in 0.91s** (CPU-only fakes; no GPU work).
- Frontend lint: exit 0. Typecheck: exit 0. Production build: exit 0 (Next.js build generated 28 static pages and dynamic routes; proxy present).
- Database integration tests: **not run** locally (no `psql` or Docker); 0 live PostgreSQL test totals. No live Supabase auth/RLS totals.

## Y. Docker/build results

- Status: **PARTIALLY COMPLETE**.
- Frontend production build: **passed** (`npm run build`, exit 0).
- Built app smoke check on `127.0.0.1:3100`: `/`, `/chat`, auth pages and all protected workspace pages returned HTTP 200 with expected titles/unconfigured markers.
- Docker build: **not run** — Docker is not installed on this laptop.
- PostgreSQL migration `004_phase11_workspace.sql`: not applied to a live database here; checked by static migration/RLS assertions and SQLite model tests only.
- Backend deployment: no deploy performed. Frontend deployment: no deploy performed.

## Z. Known limitations

- Status: **COMPLETE** (limitations listed).
- No external GPU/CUDA hardware; Python 3.14 laptop host; Unsloth and training libraries not installed. Real QLoRA training, adapters, live Evaluation Lab scoring and any real fine-tuned Emberline candidate remain blocked.
- No local Supabase credentials, so live sign-in, sign-up, OAuth, email verification, password reset, session refresh and real RLS are unverified. Implemented flows are covered only by component/proxy/unit tests.
- No local PostgreSQL or Docker, so migration `004_phase11_workspace.sql` and RLS policies were not executed against PostgreSQL and the Docker image build was not checked.
- Phase 11 backend tests run on in-memory SQLite with mock auth users; they prove API ownership logic, not PostgreSQL RLS or Supabase token behavior.
- Workflow execution was tested with a fake model router; real provider workflows, latency/cancel across processes and provider cost behavior were not run.
- No real-browser visual QA, responsive screenshots or click-through of the new auth/workspace pages. The local HTTP check only proves routes render HTML and the unconfigured state appears.
- Chat sign-in modal/legacy sidebar behavior still exists alongside new auth pages; unverified in a real browser with Supabase configured.
- Dataset validation is heuristic (regex PII, token-overlap near duplicates, script counts); it can miss obfuscated PII/duplicates and does not replace human data review.
- Training dependency pins are candidate versions checked on 2026-12-16 and must be resolver-tested on the target GPU host. Stored model-card/evaluation claims are only as accurate as imported metadata.
- Model promotion gates and compatibility flags are tested with synthetic metadata; no real adapter was loaded into the runtime or browser.
- Account export archive and Forge dataset export were tested with SQLite/mock session wrappers; Storage image export completeness with real Supabase Storage was not tested.
- No production data was modified, no model binaries were committed or stored in PostgreSQL, and no `dk_*` curated identity was replaced.

## AA. Final Phase 11 status

- Status: **PARTIALLY COMPLETE**.
- Implemented and locally verified:
  - Backend Phase 11 APIs, migration, isolation logic, Forge dataset/evaluation/registry services.
  - Auth experience (real Supabase forms, recovery/verification routes, proxy and server gates, explicit unconfigured state), onboarding, dashboard, projects, Prompt Studio, Workflow Studio, memory, library and Forge UI code.
  - Isolated training/evaluation workspace, CLI guards, dataset/config/evaluation tests, docs and base-model research.
  - All existing and new tests pass: backend 477 passed/15 skipped, frontend 167 passed, training 7 passed; lint, typecheck and production build pass.
- Blocked or not verified:
  - Real fine-tuning (Unsloth/GPU), live candidate evaluation, real adapter export/promotion and a fine-tuned Emberline candidate.
  - Live Supabase auth/OAuth/email/password-reset flows and live PostgreSQL RLS/migration execution.
  - Docker build and real-browser visual QA.
- Deployment state: **not deployed**. Commit `4362962` exists on the local branch from outside this assistant's actions; the remaining working-tree changes are uncommitted. Nothing was pushed. No model was uploaded and no production model was replaced.

## AB. Phase 11.1 audit addendum

- Pre-commit audit performed on 2026-12-17; full results are in `EMBERLINE_PHASE_11_1_AUDIT_REPORT.md`.
- Working-tree fixes hardened RLS parent ownership, per-user Forge run ids, artifact URIs/lineage/promotion metadata, explicit workflow model selection, cross-worker cancel polling, training path containment, live-eval registry checks, OTP type allowlists and metadata-only Forge UI labels.
- Added `backend/tests/test_postgres_phase11.py` and CI job `postgres-phase11`; locally PostgreSQL tests are skipped (no Docker/psql), so PostgreSQL RLS is not yet executed. Live Supabase auth and authenticated workspace browser QA remain unverified.
- Updated local totals: backend 482 passed / 18 skipped; frontend 15 files / 175 passed; training 10 passed; lint, typecheck and production build pass.
- No commit, push or deployment was made. Phase 11 status remains **PARTIALLY COMPLETE / NOT READY for production deployment** until CI PostgreSQL and live auth/browser checks pass.
