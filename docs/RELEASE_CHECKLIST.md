# Emberline Release Checklist

**Purpose:** gate a Phase 11 release without hiding blocked items.<br>
**Owner:** Puneeth Ram / authorized release operator.<br>
**Status date:** 2026-12-18. **Local release commits and safe merge are prepared; push/CI and authenticated QA remain pending. Do not deploy or apply production migrations without explicit authorization.**

Legend: `[x]` verified in this checkout/local environment; `[ ]` owner/operator action required; `[BLOCKED]` cannot be completed with current credentials/infrastructure/authorization.

## 1. Code and repository

- [x] Working tree changes reviewed; `git diff --check` exit 0; no secrets, DB files, weights, temp log or debug artifacts in repo.
- [x] External backup verified/updated: `/tmp/emberline_phase11_final_backup/` (HEAD/branch/status, feature bundles including `pre_merge_features.bundle`, tracked files archive, final patch and copied reports).
- [x] Final changes committed in logical groups: `4e1621e` identity, `581bfd8` workspace, `ddc52d6` tests, `7ddf46f` docs (see `PHASE_11_FINAL_REPORT.md` section I). `git diff --cached --check` passed for each commit.
- [x] PR #1 dirty state reconciled **locally** without reset/rebase/force push: verified `main^{tree}` equals `3f13167^{tree}` (`6353245...`) and `git diff 3f13167 main` is empty; executed `git merge --no-commit --no-ff -s ours main`, verified staged tree equals pre-merge HEAD tree, and committed merge `82a776f`.
- [ ] Push branch (`git push origin phase-10-multimodal-runtime`) **only after explicit authorization**. Do not push `main`.
- [ ] After push, confirm PR #1 is mergeable, head is the pushed release commit and base is `39d55f9`; do not merge PR #1 until authorized.

## 2. Local verification gate (final tree)

- [x] Backend full regression with disposable PostgreSQL 16.16: **714 passed, 3 skipped** (OCR host skip + 2 pgvector skips).
- [x] Training tests: **10 passed, 1 warning** (fresh rerun on release-closure tree).
- [x] Frontend lint: exit 0 (0 errors, 8 pre-existing test warnings).
- [x] Frontend typecheck: exit 0.
- [x] Frontend tests: **16 files, 191 tests passed**.
- [x] Frontend production build: exit 0.
- [x] Focused release audit tests: **8 passed**.
- [x] CI YAML parses with PyYAML and contains exactly 8 required jobs.
- [x] Fresh rerun on 2026-12-18 after all release-closure edits: backend, focused audit, training, frontend lint/typecheck/tests/build, four PostgreSQL suites and YAML validation; results recorded in `docs/PHASE11_VERIFICATION.md`.

## 3. Database and migration gate

- [ ] Apply to a **disposable test/staging database only** in this order:
  1. `supabase/migrations/0001_init.sql`
  2. `supabase/migrations/0002_phase2.sql`
  3. `supabase/migrations/0003_safety.sql`
  4. `backend/migrations/001_create_pgvector_and_embeddings.sql`
  5. `backend/migrations/002_create_collections.sql`
  6. `backend/migrations/003_create_audio_transcriptions.sql`
  7. `backend/migrations/004_phase11_workspace.sql`
  8. `backend/migrations/005_web_search_accounting.sql`
- [x] Migration 004 verified locally on PostgreSQL 16.16: Up, idempotent Up, Down, Up; 14 tables; RLS policies; non-superuser two-user isolation; route ownership; account-deletion cascade (**4 passed**).
- [x] Migration 005 verified locally on PostgreSQL 16.16: Up/idempotent Up/Down/Up, generated `user_key`, conventional PK, RLS default-deny with non-superuser role, reservation/settlement/rollback/reconciliation (**10 passed**).
- [x] JSONB/RLS suite **6 passed**; audio migration 003 suite **6 passed**.
- [BLOCKED] pgvector integration suite (2 skipped) — local PostgreSQL lacks `vector` extension.
- [ ] Upload/restore production backup and schedule migration 005 application through Supabase with explicit authorization; verify Table Editor/policies and application startup afterward. Never run rollback/destructive experiments against production.

## 4. CI and Docker gate

- [x] Remote GitHub Actions on committed `f624c4a`: run `50241441594` — all 8 jobs success (`backend`, `frontend`, `training`, `docker`, `postgres-jsonb`, `postgres-audio`, `postgres-phase11`, `postgres-web-search-accounting`).
- [ ] **Final tree CI:** local release-closure commits are not pushed; rerun all 8 jobs on the pushed release commit after authorized push. All 8 must pass; do not mark release CI-verified before this.
- [BLOCKED] Local Docker build (Docker CLI absent).
- [ ] If Docker is available locally before release, run:
  ```bash
  docker build -t emberline-api backend
  docker run --rm -d --name emberline-release -e ALLOW_GUEST=true -p 8000:8000 emberline-api
  curl -fsS http://127.0.0.1:8000/health/live
  docker exec emberline-release tesseract --version
  docker rm -f emberline-release
  ```
- [x] CI workflow does not require provider/Tavily keys; audit/Docker/health/Tesseract commands intact.

## 5. Authenticated browser QA gate (mandatory)

Required test-only inputs (never production accounts, never paste secrets in chat/commits):

- Dedicated test Supabase project URL + anon key + service-role key (backend only) + session-pooler `DATABASE_URL`.
- Test project Site URL `http://127.0.0.1:3000`; redirect URLs `/auth/callback`, `/auth/confirm`, `/reset-password` for `localhost` and `127.0.0.1`.
- Disposable confirmed test user **or** readable test inbox / test-only confirmation/recovery link method.
- Ignored `frontend/.env.local` and `backend/.env` with the test values; migrations applied to test DB only; `ALLOW_GUEST=true`; no paid provider calls required.

Runbook: `docs/PHASE11_2_AUTH_QA.md`.

- [BLOCKED] Live sign-up, email confirmation, sign-in, logout, password recovery, password reset, session persistence/refresh, protected route redirects and `/auth/callback` / `/auth/confirm` flows.
- [BLOCKED] Authenticated workspace screens at **1440×900 desktop**, **768×1024 tablet**, **390×844 true mobile via CDP**:
  - onboarding, dashboard, profile/account settings;
  - projects + project detail, Knowledge Library upload/search/delete, Prompt Studio, Workflow Studio (incl. retry/recovery disclosure), Memory (starts disabled/loading), Model Forge;
  - creator identity on hosted and local models, normal model conversation/model switch, web search disabled state, document context, multimodal capability handling, error states.
- [BLOCKED] Authenticated screenshots with no personal data; record status codes/final paths/timestamps.
- [x] Safe unauthenticated/local checks completed: Chrome CDP at 390/768/1440, no horizontal overflow (`scrollWidth === innerWidth`), landing/sign-in/privacy/guest chat/unauthenticated `/home` inspected; auth-unconfigured states show no fake session or user data.

Do not use a real production user account or production data for any destructive QA (including account deletion tests).

## 6. Security and privacy gate

- [x] Creator questions return exactly `I was created by Puneeth Ram.` before model/search/document/embedding/quota calls on server (`dk_alpha`/`dk_beta`/`dk_gamma`, server rejects local `dk_delta`) and before worker/network for local `dk_delta`; third-party provenance not intercepted.
- [x] Memory off by default; explicit consent; global/project ownership; deletion removes rows; no auto-ingest from conversations/documents.
- [x] Library reports actual retrieval method; no unconditional hybrid claim.
- [x] Workflow retry disclosure states no exactly-once external execution; explicit user retry; single active run per workflow; lease fence; retention purge excludes active runs.
- [x] Forge API metadata-only; no training/weight downloads/arbitrary paths; training tooling isolated and confirmation-gated; no private user table reads in `training/`.
- [x] `TAVILY_API_KEY`, provider keys, `SUPABASE_SERVICE_ROLE_KEY`, `DATABASE_URL` backend-only; no `NEXT_PUBLIC_*` secret names.
- [x] Web search default-off (`WEB_SEARCH_ENABLED=false`); direct fetch disabled by default; SSRF syntax/DNS/redirect checks; no DNS-rebinding claim without IP pinning.
- [x] RLS migration 005 default-deny verified with real non-superuser role; backend owner role works.
- [x] Account export v4 owner-scoped (incl. workflows/Forge metadata); deletion explicit workflow cleanup + cascade test; incomplete Storage/Auth cleanup never reports completed.
- [ ] After authenticated QA, confirm no secrets/personal data appear in screenshots, browser console, network logs or exported files; confirm service-role key absent from browser bundles.
- [ ] Recheck `pip-audit -r backend/requirements.txt` and `npm audit --audit-level=high` in final CI (passed on baseline `f624c4a`; fresh CI on release commit pending).

## 7. Deployment configuration and live release gate

### Vercel

- [ ] Confirm production branch/deployment commit matches the approved release SHA (not just a successful build of `f624c4a`).
- [ ] Set `NEXT_PUBLIC_API_BASE_URL` to Render HTTPS URL, `NEXT_PUBLIC_SUPABASE_URL`/`NEXT_PUBLIC_SUPABASE_ANON_KEY` to the production Supabase project public values; optional `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS` only for configured OAuth providers.
- [ ] Verify `NEXT_PUBLIC_*` contains no secrets/service-role/DATABASE_URL/Tavily/provider keys.

### Render

- [ ] Blueprint `render.yaml` builds `backend/` Docker image; Tesseract included; health check `/health/live`; free plan assumptions preserved.
- [ ] Required env set in dashboard: `FRONTEND_ORIGINS` exact Vercel origin(s), model provider key(s) if wanted, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_STORAGE_BUCKET`, `DATABASE_URL`.
- [ ] Optional env intentionally chosen: `TAVILY_API_KEY`, `WEB_SEARCH_ENABLED=false` (default), `WEB_SEARCH_USER_MONTHLY_CREDIT_LIMIT`, workflow lease/retention values, embedding config if semantic retrieval is wanted.
- [ ] Backend starts safely without provider/Tavily keys; `/health/live` 200; `/health/ready` reflects actual DB/OCR/inference/storage status; `/api/v1/config/public` shows `auth_enabled:true`, web search state truthfully, and no secrets.
- [ ] Confirm Render instance can reach outbound HTTPS only to intended provider/Tavily/HuggingFace hosts; CORS allows only production Vercel origin(s).

### Supabase

- [ ] Production backup taken; migrations 001–005 applied in order with explicit approval; verify Phase 11 tables, `conversations.project_id`, `profiles.onboarding_completed`, preference columns, `web_search_usage`/`web_search_reservations` RLS enabled with no public policies.
- [ ] Authentication providers/redirect URLs/Site URL configured for production domain; email confirmation/recovery SMTP verified if enabled.
- [ ] Private `generated-images` bucket exists with owner-only policies.
- [ ] Two-user production/staging isolation smoke check (non-destructive) with two disposable test accounts: foreign resource IDs return 404/no data; RLS blocks anon/authenticated direct access to server-owned tables.

### Live external checks (only with explicit authorization)

- [ ] Live model/vision/audio/image generation smoke test with approved keys; verify safe errors on missing keys/429.
- [ ] Live Tavily smoke test if web search approved; verify citations, quota accounting and restore default-off state if desired.
- [ ] Confirm no paid requests in CI, startup or discovery; no training/weights launch.
- [ ] Confirm privacy page/provider disclosures match enabled providers.

## 8. Release approval

- [ ] All mandatory blocks above cleared, or release explicitly approved with documented accepted exceptions.
- [ ] Final 8/8 CI run on the release SHA recorded with commit SHA/run URL.
- [ ] Authenticated browser QA evidence recorded (screenshots, viewport sizes, status codes) without secrets/personal data.
- [ ] Release operator signs off: date, commit SHA, CI run, deployed Vercel/Render versions, migration 005 verified.
