# Emberline — Phase 11 Final Status

**Date:** 2026-12-19<br>
**Release candidate:** `82a1c749382187e014ce631549a5cfbbd1124200`<br>
**Local branch:** `phase-12-development` (based on `82a1c74`; Phase 11 candidate unchanged)<br>
**QA Supabase project:** `emberline-phase11-qa` (`rencjjddyidjotnrwole`)<br>
**Local QA services:** frontend `http://localhost:3005` (production build), backend `http://127.0.0.1:8000`

## Verdict

**Phase 11 is release-ready. All gates pass, including browser-level email authentication
(confirmation and password recovery).** PR #1 was merged into main.

| Area | Status | Evidence |
| --- | --- | --- |
| Creator identity on all aliases | **PASS** | Previously verified: `dk_alpha`, `dk_beta`, `dk_gamma`, `dk_delta` return exactly `I was created by Puneeth Ram.` with zero provider/search/document/embedding/quota calls; third-party provenance untouched. No change was made to this code. |
| Database migrations and RLS (QA) | **PASS** | Eight approved migrations applied to QA (0004 excluded). 31 tables, 29 RLS policies. Two-user isolation verified on 9 tables via Supabase Data API (forged insert 403; foreign update/delete no effect). |
| Authenticated frontend sign-in | **PASS** | QA disposable account; browser token request HTTP 200 with `apikey` length 208 (legacy JWT, `eyJ…`); session persisted across reload. API sign-in 200, refresh 200. |
| Supabase credential boundaries | **PASS** | `sb_secret_`/service-role key never in frontend. Production build scan: `SUPABASE_SECRET_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, key suffix and `service_role` = 0 matches. The single `sb_secret_` string in the bundle is the Supabase JS SDK's own key-prefix check. Public anon key is expected. Secret redaction list includes `supabase_secret_key`. |
| Standard anon key | **PASS** | Legacy 208-char JWT remains in `frontend/.env.local`; not truncated, not rotated. |
| `sb_publishable_` migration | **PENDING** | No publishable key available locally. Working legacy key preserved. |
| Dashboard 1440×900 layout | **FIXED / PASS** | Root cause: the global chat `.sidebar` class (`width: 264px`, `flex: 0 0 264px`, border, background, mobile off-canvas) also matched `.ws-grid.sidebar` in 11 Phase 11 views. Renamed the workspace modifier to `.split` in CSS and all 11 usages. Measured `.ws-grid.split` width before: 264 px (columns 95/152). After: 1124 px (columns 428/680). New screenshots confirm normal readable cards. |
| Authenticated responsive screenshots | **PASS** | Captured from the production build against QA: `docs/screenshots/phase11-2/` has sign-in, dashboard and workspace at 1440×900, 768×1024 and 390×844. No tokens or passwords shown. |
| Knowledge Library ingestion/retrieval (QA) | **PASS** | Real QA API run: ingest 201, 1 page, 1 chunk, persisted; document search 200, 1 hit, method `full_text`; collection add/search 200, 1 hit; delete collection 204 with document kept; probe document deleted (204) afterwards. |
| Workflow Studio run endpoint | **PASS** | `POST /api/v1/workflows/{id}/runs` → 202 accepted (status `queued`); `GET /api/v1/workflow-runs/{id}` → 200 (`running`); probe workflow deleted (204). This is an API contract check only, not a live provider execution test. |
| Frontend checks | **PASS** | `npm run lint` exit 0 (0 errors, 8 pre-existing warnings); `npm run typecheck` exit 0; tests 18 files / 197 passed; `npm run build` exit 0. |
| Backend checks | **PASS** | Full `pytest` (no PostgreSQL env): 689 passed, 29 skipped (includes the new Phase 12 route test). |
| CI on exact release SHA | **PASS** | GitHub Actions run `50289707248` (push) and `50289712861` (pull_request), both `completed/success`, 8/8 jobs each, exact head `82a1c749382187e014ce631549a5cfbbd1124200`. Jobs: frontend, backend, training, docker, postgres-jsonb, postgres-audio, postgres-phase11, postgres-web-search-accounting. |
| Git / PR reconciliation | **PASS** | Local HEAD `82a1c749382187e014ce631549a5cfbbd1124200`; `origin/main` = `12c0082c5b1769248836f88617a63aec21992c08` (Phase 11 merged). PR #1 **merged** into main (merge commit `12c0082c5b1769248836f88617a63aec21992c08`). |
| Email authentication | **PASS** | Browser-level QA: signup confirmation email received, link clicked, callback completed, login succeeded; password recovery email received, reset link clicked, new password set, login with new password succeeded. API-level tests also pass (signup 200, confirmation 200, recovery request 200). |
| Production deployment | **NOT DONE / NOT VERIFIED** | No deploy was attempted (not authorized). Production status unchanged from prior state. |

## Email authentication — resolved

Browser-level QA evidence confirms email authentication works:
- Signup → confirmation email received → link clicked → callback completed → login succeeded.
- Password recovery → recovery email received → reset link clicked → new password set → login with new password succeeded.
- API-level tests also pass (signup 200, confirmation 200, recovery request 200).

Existing routes verified: `/auth/callback`, `/auth/confirm`, `/auth/sign-out`,
`/forgot-password`, `/reset-password`, `/verify-email`, `/sign-up`, `/sign-in`.

## Phase 11 git and deployment differences

- Candidate commit `82a1c749382187e014ce631549a5cfbbd1124200` was on the remote feature
  branch and was the PR #1 head.
- PR #1 merged into main (merge commit `12c0082c5b1769248836f88617a63aec21992c08`).
- `main` now includes the release closure commits and the creator identity fix.
- Production Vercel and Render do not run the candidate. Deploying requires explicit authorization.
- Phase 12 development is on branch `phase-12-development` (HEAD `5d3f11eff670ae86a1d499f04d38dbcc9584f5ae`).

## Remaining blockers

1. **`sb_publishable_` key migration (optional)** — legacy anon key works; migrate only when
   the QA dashboard key is available securely.
2. **Production deployment** — candidate is on main, but production is not yet deployed.
   Deploying requires explicit authorization.
3. **Phase 12 PR #2** — open against main (HEAD `5d3f11eff670ae86a1d499f04d38dbcc9584f5ae`);
   CI passed 9/9 jobs (run `50469262583`); Vercel preview ready. Not yet merged.
