# Phase 11.2 authentication and authenticated browser QA runbook

## Current status (2026-12-18, Phase 11 final completion)

**Blocked: no dedicated Supabase test project credentials are available in this workspace.**

Verified without printing values:

- `frontend/.env.local` has `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` present but empty (length 0).
- No `backend/.env` exists and no `TEST_SUPABASE_*` variables are set.
- The local environment has no `docker` CLI, Playwright or system `psql`. A portable PostgreSQL 16.16 binary was used only for disposable local backend database tests (see `docs/PHASE11_VERIFICATION.md`). Chrome is available; unauthenticated/public screens can be checked, but authenticated browser QA still needs the test Supabase inputs below.

Because no live session can be created, the following are **not verified** in Phase 11.2 and no authenticated screenshots were captured:

- live Supabase sign-up, email confirmation, sign-in, session persistence/refresh, logout, password recovery and reset;
- authenticated browser QA of onboarding, dashboard, projects, project detail, Prompt Studio, Workflow Studio, Memory, Library, Account settings, Model Forge and modals.

Existing automated tests still cover the mock/unit contract (`backend/tests/test_auth.py`, `frontend/tests/phase11-auth.test.tsx`, `phase11-proxy.test.ts`, `phase11-auth-routes.test.ts`). Those tests are **not** evidence of live Supabase authentication. Never fabricate a session, seed fake auth cookies, or present HTTP 200 responses as visual QA.

## Exact test prerequisites

Use **only a dedicated Supabase test project** and disposable test data. Never point these steps at production, never use a real user's account and never paste secrets into chat, commits, issues or screenshots.

### 1. Supabase test project setup

1. Create (or use) a dedicated test Supabase project, separate from production.
2. Authentication → Providers → Email: enable Email.
3. Authentication → URL Configuration:
   - Site URL: `http://127.0.0.1:3000`
   - Redirect URLs: `http://127.0.0.1:3000/auth/callback`, `http://127.0.0.1:3000/auth/confirm`, `http://127.0.0.1:3000/reset-password`, `http://localhost:3000/auth/callback`, `http://localhost:3000/auth/confirm`, `http://localhost:3000/reset-password`
4. For email confirmation and password recovery, configure one of:
   - a test SMTP/inbox the operator can read (for example a Supabase test inbox or a local mail catcher), or
   - manual click-through of confirmation/recovery links from the test inbox, or
   - a test-only admin API helper that generates links for the disposable test user.
   Do not disable confirmation in a shared project permanently; record whichever test-only setting is used.
5. Apply the migrations to the test database only: baseline `supabase/migrations/0001_init.sql`, `0002_phase2.sql`, `0003_safety.sql`, then `backend/migrations/001_create_pgvector_and_embeddings.sql`, `002_create_collections.sql`, `003_create_audio_transcriptions.sql`, `004_phase11_workspace.sql`, `005_web_search_accounting.sql` (see `docs/DEPLOYMENT.md`). Do not modify any production database.
6. Create a disposable confirmed test user in the test project (for example `qa-11-2+<date>@example.test`) with a unique test password. Do not use a personal email or password.

### 2. Local environment files (ignored, never committed)

`frontend/.env.local`:

```env
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
NEXT_PUBLIC_SUPABASE_URL=<test project URL>
NEXT_PUBLIC_SUPABASE_ANON_KEY=<test project anon key>
```

`backend/.env` (local only):

```env
ENVIRONMENT=development
FRONTEND_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
SUPABASE_URL=<test project URL>
SUPABASE_ANON_KEY=<test project anon key>
SUPABASE_SERVICE_ROLE_KEY=<test project service_role key; backend only>
SUPABASE_STORAGE_BUCKET=generated-images
DATABASE_URL=<test project session pooler URL>
ALLOW_GUEST=true
WORKFLOW_LEASE_SECONDS=60
WORKFLOW_QUEUED_STALE_SECONDS=120
WORKFLOW_RETENTION_DAYS=30
WORKFLOW_MAINTENANCE_INTERVAL_SECONDS=300
```

Do not add the service-role key or `DATABASE_URL` to the frontend. No model provider keys are required for authentication QA. Do not trigger paid provider requests during QA: Workflow Studio layout, save, cancel/retry/delete and honest error states can be checked without pressing Start run with a paid model, or against seeded disposable test runs. A live provider execution check is a separate operator-approved step.

### 3. Start services

```bash
# terminal 1 (backend)
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# terminal 2 (frontend)
cd frontend
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Start both on `127.0.0.1` with the test env files loaded by the apps. Confirm `/api/v1/config/public` reports `auth_enabled: true` and `/health/live` is healthy.

## Authentication checks and evidence to record

Record only status codes, final paths, timestamps and non-sensitive test identifiers. Never record tokens, keys, passwords or personal data.

| Check | Steps | Expected evidence |
| --- | --- | --- |
| Sign-up | `/sign-up` with the disposable test email and password | Account created; UI requests email confirmation; test row exists only in test project |
| Email confirmation | Open confirmation link from test inbox or `/auth/confirm?token_hash=...&type=signup` | Session established; safe redirect to `/home` |
| Sign-in | `/sign-in` with confirmed test user | Session cookies set; redirect honours only internal `next` |
| Session persistence | Reload `/home` and open a second protected route | Still signed in; no redirect to `/sign-in` |
| Session refresh | Wait past access-token expiry (or force refresh in test project) and navigate | Cookie refresh keeps session; no auth error |
| Logout | Use sign-out control / `/auth/sign-out` | Redirect to sign-in; protected route returns to sign-in; session cleared |
| Password recovery | `/forgot-password` with test email | Recovery email delivered to test inbox; no account-enumeration leak in UI |
| Reset password | Open recovery link → `/reset-password`; set new test password, then sign in | New password works; old password fails |
| Protected routes | Signed out, open `/home`, `/projects`, `/prompts`, `/workflows`, `/memory`, `/library`, `/account`, `/forge`, `/onboarding` | Server-side redirect to `/sign-in`; `/chat` stays guest-accessible |
| Backend token validation | `GET /api/v1/profile` with no token, malformed token, invalid token, and valid test session token | 401 for missing/invalid; 200 for valid test token; no token printed |
| Safe redirects | Try `/sign-in?next=https://evil.example`, `//evil.example`, `/\evil.example`, `/unknown`, `/projects?x=1` | External/hostile targets fall back to `/home`; allowed internal path works |

## Authenticated browser QA checklist and screenshots

Use Chrome (real browser automation or manual Chrome DevTools) with a real test session. Capture genuine screenshots with no personal data. Store them in `docs/screenshots/phase11-2/` and reference them in the Phase 11.2 report.

For every screen check desktop (1440×900) and true mobile (390×844 via CDP `Emulation.setDeviceMetricsOverride`; Chrome headless `--window-size` alone can clip below about 500 px):

- Onboarding
- Dashboard
- Projects list and project detail
- Prompt Studio
- Workflow Studio (including interrupted run status, Retry and Delete run controls, retention note)
- Memory
- Library
- Account settings (including deletion confirmation copy; do not delete a real account)
- Model Forge (status distinctions REGISTERED / VALIDATED / EVALUATED / PROMOTED / RUNTIME VERIFIED; promotion modal says metadata only)
- Modals and confirmations

For each screen check: layout/no horizontal overflow, loading state, empty state if safe, real API-loaded data, error message rendering with a controlled invalid input, keyboard navigation (Tab/Shift+Tab/Enter/Escape), visible focus states, form validation and confirmation dialogs. Use only disposable test data created in the test project.

Suggested screenshot names: `phase11-2-onboarding-desktop.png`, `phase11-2-dashboard-desktop.png`, `phase11-2-projects-mobile.png`, `phase11-2-workflow-interrupted.png`, `phase11-2-forge-promotion-modal.png`, and so on.

### Status in this checkout

All items above are **blocked** until the test Supabase variables and a disposable test user exist locally. No authenticated screenshots have been placed in `docs/screenshots/phase11-2/` because none could be captured honestly. Code-level fixes made during the final completion pass (deterministic creator answers on all four aliases, honest retrieval/memory labels, workflow retry disclosure and returning-user onboarding redirect) are implemented and covered by unit/focused tests, but do not replace live authenticated QA. Minimum inputs required remain: a dedicated test Supabase project URL + anon key + service-role key + session-pooler `DATABASE_URL`, and a disposable confirmed test user or readable test inbox for confirmation/recovery links.
