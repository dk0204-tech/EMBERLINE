# Phase 11 Verification Evidence

**Date:** 2026-12-18<br>
**Workspace:** `C:\Users\ADMIN\Documents\GitHub\EMBERLINE` (Windows, Git Bash)<br>
**Committed baseline:** `f624c4af6f6a7b936206e9dea19f6143327eb10f` (`phase-11`, also remote feature HEAD)<br>
**Local release-closure commits:** `4e1621e`, `581bfd8`, `ddc52d6`, `7ddf46f`, merge `82a776f` (not pushed; documentation-closure follow-up commit next)<br>
**Final working tree:** clean; no push, deployment, production migration, paid provider call, training launch or weight download was performed. Local commits and the safe `-s ours` merge were performed as part of this release-closure task.

Verdict: **BLOCKED** — local implementation, regression and safe local Git reconciliation are complete, but authenticated browser QA requires a dedicated test Supabase setup and all 8 CI jobs must pass on the pushed release commit. See `PHASE_11_FINAL_REPORT.md` for the full verdict and matrix.

## 1. Environment and preservation

- Python `3.14.5`, Node `v26.13.1`, npm `11.20`, Next.js `16.5.1`.
- Initial Git state recorded: branch `phase-10-multimodal-runtime`, HEAD `f624c4a`, main `39d55f9`, clean tree at backup time.
- External backup: `/tmp/emberline_phase11_final_backup/` with `HEAD.txt`, `branch.txt`, `status.txt`, `repo_features.bundle`, `tracked_files.tar.gz`, `worktree.patch` (empty initially because tree was clean), `final_worktree.patch`, copied release reports and `pre_merge_features.bundle` (all four local closure commits before the merge).
- Portable PostgreSQL 16.16 Windows binaries downloaded from EDB, checksum verified (`aef2668e9caf7cb7106335b57b098cb400afe9796912a28f9404de0f5d075ac1` for the zip), extracted to `/tmp/pg16`; disposable local trust-auth cluster on `127.0.0.1:5433` (never production).
- No existing Phase 11 work was removed; no reset/clean/rebase/force push was used.

## 2. Exact local regression commands and results

### Backend full regression (disposable PostgreSQL 16.16)

```bash
export PATH="/tmp/pg16/pgsql/bin:$PATH"
dropdb -h 127.0.0.1 -p 5433 -U postgres --if-exists emberline_full
createdb -h 127.0.0.1 -p 5433 -U postgres emberline_full
cd backend
export TEST_DATABASE_URL="postgresql://postgres:postgres@127.0.0.1:5433/emberline_full"
export TEST_DATABASE_ASYNC_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/emberline_full"
ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q -rs
```

Result: **714 passed, 3 skipped, 2 warnings in 78.51s** (exit 0), freshly rerun on 2026-12-18 on the release-closure tree.

- Skips:
  - `tests/test_ocr.py:79` — Tesseract binary not installed on host.
  - `tests/test_postgres_vector.py:148` and `:163` — PostgreSQL `vector` extension not installed; pgvector prerequisites unavailable.
- Warnings:
  - `tests/test_ocr.py::test_pdf_text_extraction` — PyMuPDF `fitz` FutureWarning.
  - `tests/test_postgres_phase11.py::test_application_ownership_with_postgres_routes` — `SAWarning: DELETE statement on table 'workflow_steps' expected to delete 1 row(s); 0 were matched` due DB cascade ordering in route test; route deletion still returns 204 and removes the rows.

### Focused release audit (final wording)

```bash
cd backend
ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q tests/test_phase11_4_release_audit.py
```

Result: **8 passed** (exit 0). Covers required creator variants, third-party negatives, all four alias provenance mappings, zero provider/web/doc calls on creator questions (`dk_alpha`, `dk_beta`, `dk_gamma`, server rejection of `dk_delta`), migration static audit, render/deployment config, Forge/training safety and workflow retry policy wording.

### PostgreSQL suites (disposable local databases)

```bash
export PATH="/tmp/pg16/pgsql/bin:$PATH"
BASE="postgresql://postgres:postgres@127.0.0.1:5433"
cd backend
export TEST_DATABASE_URL="$BASE/<db>"
export TEST_DATABASE_ASYNC_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/<db>"
ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q -rs tests/<suite>.py
```

| Suite | Database | Result |
| --- | --- | --- |
| `tests/test_postgres_jsonb.py` | `emberline_jsonb` | **6 passed** |
| `tests/test_postgres_audio.py` | `emberline_audio` | **6 passed** |
| `tests/test_postgres_phase11.py` | `emberline_phase11` | **4 passed** — includes migration 004 Up/idempotent Up/Down/Up, 14 tables, non-superuser `rls_tester` CRUD/cross-parent denial, route ownership, and account deletion cascade over all 14 Phase 11 tables |
| `tests/test_postgres_web_search_accounting.py` | `emberline_accounting` | **10 passed** — includes migration 005 Up/idempotent Up/Down/Up, non-superuser RLS default-deny (`SELECT` 0 rows, `UPDATE`/`DELETE` 0 rows, `INSERT` raises `InsufficientPrivilegeError`), owner counters/reservations, duplicate request IDs, settlement/rollback idempotency, UNKNOWN reconciliation |
| `tests/test_postgres_vector.py` | disposable isolated cluster | **2 skipped** — `PostgreSQL 'vector' extension is not installed in this PostgreSQL installation; pgvector integration prerequisites are unavailable.` |

### Training

```bash
cd training
PYTHONPATH=.:../backend python -m pytest -o addopts="" -q
```

Result: **10 passed, 1 warning** (exit 0). The summary warning is anyio `PytestRemovedIn10Warning` (`CallSpec2` rename); pytest-asyncio also prints its unset loop-scope deprecation on stderr.

### Frontend (release-closure tree)

```bash
cd frontend
npm run lint
npm run typecheck
npm run test -- --run
npm run build
```

Results:

- `npm run lint`: exit 0, **0 errors, 8 warnings** (pre-existing unused `_input`/`_init` in `tests/phase11_3.test.tsx`).
- `npm run typecheck`: exit 0 (`tsc --noEmit`).
- `npm run test -- --run`: exit 0, **16 test files passed, 191 tests passed**.
- `npm run build`: exit 0, all routes compiled including `/home`, `/onboarding`, `/projects`, `/projects/[id]`, `/prompts`, `/workflows`, `/memory`, `/library`, `/account`, `/forge`, auth routes and proxy.

## 3. Creator identity verification

- Required exact string: `I was created by Puneeth Ram.`
- Server (`backend/app/services/product_identity.py` + `backend/app/api/routes/chat.py`):
  - Required variants (`Who created you?`, `Who created Emberline?`, `Who made Emberline?`, `Who built Emberline?`, `Who developed Emberline?`, `Who founded Emberline?`, `Who owns Emberline?`, `Who is your creator?`, `Who is the developer behind Emberline?`, `Who is the founder of this product?`) return exact string for `dk_alpha`, `dk_beta`, `dk_gamma`.
  - Tests send `document_ids` and `web_search: true`; recorder/provider/web stub counts remain zero, the web usage snapshot is unchanged, and test secret strings are absent from responses.
  - Server rejects `dk_delta` with 400 `model_local_only` without provider/web calls.
  - Third-party questions (`Who developed Gemini?`, `Who developed the Gemini model?`, `Who created Python?`, `Who trained Qwen?`, `Who owns Gemini and does Emberline use it?`, mixed creator+Gemini phrase) remain on normal handling.
- Client (`frontend/lib/brand.ts` + `frontend/hooks/useChat.ts`):
  - `deterministicCreatorAnswer()` mirrors the server for `dk_delta`.
  - Frontend test answers six creator variants in local mode with zero worker calls and zero fetch calls; third-party questions return `null`.
- Upstream provenance remains: `dk_alpha` → Google, `dk_beta` → OpenAI, `dk_gamma`/`dk_delta` → Alibaba's Qwen team.

## 4. Web-search accounting and RLS verification

- Migration `backend/migrations/005_web_search_accounting.sql` executed on PostgreSQL 16.16 (Up → idempotent Up → Down → Up) via `test_postgres_web_search_accounting.py`.
- Migration generates `user_key` with `GENERATED ALWAYS AS (COALESCE(user_id, '__global__')) STORED` and uses `PRIMARY KEY (provider, billing_period, user_key)`.
- RLS enabled on `web_search_usage` and `web_search_reservations` with no `CREATE POLICY`; non-owner role with table grants sees 0 rows, updates/deletes 0 rows, insert raises `asyncpg.InsufficientPrivilegeError`; owner role sees `credits_used == 2` and remaining 8 in the test scenario.
- Durable accounting tests cover global/per-user quotas, atomic reservation, duplicate request protection, settlement, rollback, fail-closed errors, UNKNOWN reconciliation and conservative provider-usage estimates.
- Default `WEB_SEARCH_ENABLED=false` confirmed in config/render; local `/api/v1/config/public` with no key reports `web_search.enabled:false`, `configured:false`, `available:false`, `paid_fallback:false`.
- Direct fetching: `DIRECT_FETCH_DISABLED = True` default in `web_search/security.py`; no DNS-rebinding protection claimed.

## 5. Remote CI and PR state (public GitHub API, 2026-12-18)

- Workflow run `50241441594`: `completed` / `success` on `f624c4af6f6a7b936206e9dea19f6143327eb10f` (https://github.com/dk0204-tech/EMBERLINE/actions/runs/50241441594).
- Jobs all `success`: `frontend`, `postgres-audio`, `training`, `backend`, `docker`, `postgres-jsonb`, `postgres-web-search-accounting`, `postgres-phase11`.
- PR #1 remote state at the 2026-12-18 public API snapshot: `open`, `mergeable: false`, `mergeable_state: dirty`, head `f624c4a`, base `39d55f9`. It is not re-queried after local commits because nothing was pushed.
- Main-only commit `39d55f9` has the same tree as feature ancestor `3f13167` (`main^{tree}` = `3f13167^{tree}` = `6353245fbc9ac6bdb10e136c59fbc3fa34eadb2a`; `git diff 3f13167 main` empty; no main-only content lost). Local merge commit `82a776f` was created with `git merge --no-commit --no-ff -s ours main`; its tree equals the pre-merge HEAD tree. `main` is now an ancestor of the branch.
- Local release-closure commits: `4e1621e`, `581bfd8`, `ddc52d6`, `7ddf46f`, merge `82a776f`; not pushed. PR #1 mergeability will update only after authorized push.
- CI YAML validated locally with PyYAML: exactly 8 required jobs present.

**Caveat:** Remote CI covers baseline `f624c4a` only, not the local release-closure commits. Authorized push of `phase-10-multimodal-runtime` and a fresh 8/8 CI run on the pushed SHA are required before release CI verification.

## 6. Unauthenticated browser QA evidence

- Local backend `uvicorn app.main:app --host 127.0.0.1 --port 8000` with `ALLOW_GUEST=true` and no provider/Tavily/DB keys; local production frontend `next start --hostname 127.0.0.1 --port 3000`.
- Endpoint checks:
  - `GET /health/live` → `200 {"status":"ok"}`.
  - `GET /health/ready` → `503 {"status":"degraded", ...}` with explicit `database_not_configured`, `rate_limiter_local`, `inference_not_configured`, `image_generation_not_configured`, `storage_not_configured`, `ocr: unavailable` (expected in unconfigured local environment).
  - `GET /api/v1/config/public` → `auth_enabled:false`, `guest_mode:true`, `web_search.enabled:false`, product creator `Puneeth Ram`, four model identity provenance rows; no secrets.
- Real Chrome headless via CDP (`Emulation.setDeviceMetricsOverride`, not window-size alone) at:
  - 390×844 mobile
  - 768×1024 tablet
  - 1440×900 desktop
- Pages and DOM metrics (`document.documentElement.scrollWidth` / `window.innerWidth`):

| Page | Viewports | Result |
| --- | --- | --- |
| `/` landing | 390, 768, 1440 | `scrollWidth === innerWidth` (390/768/1440); hero, CTA, nav and visuals rendered |
| `/sign-in` | 390, 768, 1440 | `scrollWidth === innerWidth`; explicit “Authentication is not configured”; no fake session/data |
| `/chat` guest | 390, 1440 | `scrollWidth === innerWidth`; unconfigured model notice, local `dk_delta` recommendation, Search Web disabled/unconfigured notice, guest-mode sidebar |
| `/privacy` | 1440 | readable privacy/provider notice |
| `/home` unauthenticated | 1440 | 200 explicit “Accounts not configured / This workspace needs authentication … no data is shown”; no user data exposed |

- True mobile CDP screenshots visually confirmed no clipping; earlier narrow screenshots taken with `chrome --window-size=390,844` showed clipping because of the headless minimum-width artifact, not document overflow (`scrollWidth === innerWidth`).
- Screenshots and Chrome profiles were stored only in the system temp folder and deleted after review. No screenshots were committed. No authenticated screens were tested or claimed.

## 7. Blocked items and exact required inputs

1. **Authenticated browser QA / live Supabase auth — BLOCKED.** Missing: dedicated test Supabase project URL, anon key, service-role key (backend only), session-pooler `DATABASE_URL`; disposable confirmed test user or readable test inbox; ignored local env files. Run `docs/PHASE11_2_AUTH_QA.md` against a test project only. This is the primary reason the final verdict is `BLOCKED` rather than release-ready.
2. **Fresh CI on release-closure commits — BLOCKED pending push authorization.** Local commits `4e1621e`..`82a776f` plus the documentation-closure commit exist; remote branch still points at `f624c4a`. Authorized operator must push `phase-10-multimodal-runtime` only and confirm all 8 jobs pass on the new SHA.
3. **Local Docker build — BLOCKED (no Docker CLI).** Remote `docker` job passed on `f624c4a`; release-closure commits are not built locally or in CI yet.
4. **Live deployment/production migration verification — BLOCKED (no tokens/CLI/dashboard access).** Vercel, Render and Supabase production state and migration 005 application are not verified; no production changes were made.
5. **Live Tavily/provider verification — BLOCKED (no keys/paid authorization).** Web search remains disabled by default; no paid requests were made.
6. **pgvector integration — BLOCKED by missing `vector` extension locally.** 2 tests skip cleanly; run on PostgreSQL 16 with pgvector if required.

## 8. Final verdict

**BLOCKED** — local Phase 11 implementation, repairs, PostgreSQL 16 execution, full regression, safe unauthenticated UI checks and safe local Git reconciliation (commits and merge `82a776f`) are complete and passing. Phase 11 is **not release-ready** until authenticated browser QA is completed in a dedicated test Supabase environment and all 8 CI jobs pass on the pushed release commit. See `PHASE_11_FINAL_REPORT.md` and `docs/RELEASE_CHECKLIST.md`.
