# Emberline — Phase 11 Final Report

**Date:** 2026-12-18<br>
**Repository:** https://github.com/dk0204-tech/EMBERLINE<br>
**Branch:** `phase-10-multimodal-runtime`<br>
**Committed baseline:** `f624c4af6f6a7b936206e9dea19f6143327eb10f` (`phase-11`)<br>
**Release-closure commits:** `4e1621e`, `581bfd8`, `ddc52d6`, `7ddf46f`, merge `82a776f` (local; documentation-closure follow-up commit next; not pushed)<br>
**Main:** `39d55f9ac84b04de139c35bf308b9adff5711c13` (now an ancestor of the feature branch)<br>
**Remote feature branch:** `origin/phase-10-multimodal-runtime` at `f624c4a` (push pending authorization)<br>
**PR:** #1 (open; remote head `f624c4a`, `mergeable: false`, `mergeable_state: dirty` until authorized push)

## A. Executive verdict

## **BLOCKED**

Phase 11 implementation, local repairs and local regression are complete and green. It is **not** yet valid to call this release-ready:

1. **Authenticated browser QA is blocked.** No dedicated Supabase test project credentials, disposable confirmed test user or readable test inbox exist in this environment. Live sign-up, email confirmation, login, logout, password recovery/reset, session refresh, protected-route behavior and authenticated workspace screens were therefore not exercised in a real authenticated browser session.
2. **Fresh CI on the release-closure commits has not run.** Remote GitHub Actions run `50241441594` passed all 8 jobs only on baseline HEAD `f624c4a`. The release-closure work is committed locally through `82a776f` (plus a documentation-closure follow-up commit), but the branch has not been pushed and no new CI run exists. CI must pass on the pushed release SHA.
3. **Local Docker CLI is unavailable.** The backend image build and in-image health/Tesseract checks are not executed on this machine; they are only CI-verified for `f624c4a` (`docker` job).
4. **Live external verification remains unavailable/by authorization:** live Tavily/provider calls, production Vercel/Render/Supabase inspection and production migration application were not performed.

All independent local work is complete and committed. The code is ready for an authorized push to run final CI, but the release verdict remains `BLOCKED` until authenticated browser QA is done in a dedicated test environment and all 8 CI jobs pass on the pushed release commit. Local logical commits and the safe local `-s ours` merge were created as part of this release-closure task. No push, PR merge, deployment, production migration, paid provider call, training launch or weight download was performed.

---

## B. Completed implementation

Existing Phase 11.1–11.4 work committed in `f624c4a` was preserved. This final pass added or repaired:

- **Creator identity (server + browser-local):**
  - Reworked `backend/app/services/product_identity.py` to use anchored/full-match patterns for creator/developer/founder/owner/builder questions about Emberline and this product, including “Who made/created/built/developed/founded/owns Emberline/you/this product” variants and “Who is the developer behind Emberline?” / “Who is the founder of this product?”.
  - Required response is exactly `I was created by Puneeth Ram.`; third-party provenance questions (`Who developed Gemini?`, `Who created Python?`, `Who trained Qwen?`, mixed third-party/Emberline questions) are not intercepted.
  - Server `chat.py` now skips document retrieval/embedding context for deterministic identity answers too (previously only confidentiality refusals skipped it). Creator answers make zero provider, web-search, extraction, quota or embedding calls.
  - Added `deterministicCreatorAnswer()` in `frontend/lib/brand.ts` and wired `frontend/hooks/useChat.ts` so browser-local `dk_delta` answers creator questions deterministically before the worker, `/api/v1/chat/web-context` or any network request.
  - Preserved upstream provenance: `dk_alpha` = Google (Gemini), `dk_beta` = OpenAI (GPT-OSS), `dk_gamma`/`dk_delta` = Alibaba's Qwen team (Qwen/Qwen2.5); `dk_delta` remains browser-local and server-rejected with no provider calls.
- **Web-search accounting/RLS verification:** added non-superuser role test in `backend/tests/test_postgres_web_search_accounting.py`; migration 005 Up/idempotent Up/Down/Up and RLS default-deny are verified against real PostgreSQL 16.16.
- **Account lifecycle:**
  - Returning users with `onboarding_completed=true` are redirected from `/onboarding` to `/home` in `OnboardingFlow.tsx`.
  - Account export format version 4 in `backend/app/api/routes/account.py` now includes workflow definitions/runs/steps and Forge datasets/experiments/evaluations/artifact metadata alongside workspace/projects/prompts/memory/preferences, keeping export owner-scoped and excluding binary weights.
  - Added PostgreSQL test proving account deletion explicitly removes workflow rows and cascades through all 14 Phase 11 tables while preserving User B's rows.
- **Memory honesty:** `MemoryWorkspace.tsx` starts with memory disabled/loading until the server confirms saved preferences; the toggle is disabled while loading.
- **Knowledge Library honesty:** `LibraryWorkspace.tsx` no longer unconditionally claims hybrid retrieval; it labels `Lexical + optional semantic` and reports the actual retrieval method when semantic embeddings are not configured.
- **Workflow retry policy:** `backend/app/services/workflows.py` and `WorkflowStudio.tsx` explicitly state that an unfinished/failed step may already have reached the provider, retrying can repeat that provider call, and exactly-once external provider execution is not guaranteed.
- **PostgreSQL vector test fixture:** fixed Windows `initdb` role creation (`-U postgres`) and made `test_postgres_vector.py` skip cleanly when the PostgreSQL installation lacks the `vector` extension instead of hanging/erroring.
- **Documentation:** updated `README.md`, `docs/PRODUCT_IDENTITY.md`, `docs/WEB_INTELLIGENCE.md`, `docs/TESTING.md`, `docs/SECURITY.md`, `docs/ARCHITECTURE.md`, `docs/PHASE11_2_AUTH_QA.md`; added `docs/RELEASE_CHECKLIST.md` and `docs/PHASE11_VERIFICATION.md`.
- **Preserved features:** Projects/Knowledge Library, Prompt Studio, Workflow Studio durable runs/recovery/cancellation/retention, user-controlled Memory, Model Forge metadata/validation/promotion gate and isolated training tooling, Web Intelligence adapters/SSRF/default-off configuration, multimodal runtime/provider aliases, and Supabase Auth/route protections.

---

## C. Security findings

No unresolved critical or high-severity defect was confirmed in the local audit after the fixes below. This is not a formal penetration test or security certification.

| ID | Severity | Finding | Fix / status | Remaining risk |
| --- | --- | --- | --- | --- |
| S1 | High (pre-fix) | Deterministic creator handler ran before web/rate-limit accounting, but document retrieval still executed afterward if `document_ids` were supplied; semantic retrieval could call an embedding model for a creator question. | Fixed `chat.py`: identity answers now take the same no-document/no-embedding path as refusals; regression test supplies `document_ids` and `web_search: true` and asserts zero calls/quota. | None known in local code. |
| S2 | High (pre-fix) | Browser-local `dk_delta` did not intercept creator questions, so they reached local model inference instead of the deterministic answer. | Added client deterministic handler before local worker/network and tests proving zero worker/network calls for all required variants. | Local model files themselves are not changed; no hosted fallback exists. |
| S3 | Medium | Workflow retry UI/service could imply completed steps are never repeated without clearly disclosing that a failed/interrupted step may already have reached the provider. | Added explicit non-exactly-once policy in service docstrings and UI; local wording test passes. | Exactly-once external execution is not guaranteed; provider may have processed a failed/interrupted step. |
| S4 | Medium | Memory workspace initialized its toggle as enabled before server preference loaded. | Starts disabled/loading and disables toggle until confirmed; unit/lint/build checks pass. | Live authenticated UI behavior still requires browser QA. |
| S5 | Medium | Library UI unconditionally claimed hybrid retrieval even when embeddings were not configured. | UI now says `Lexical + optional semantic` and reports actual method; backend already reports method/falls back. | Semantic retrieval requires an embedding model/vector prerequisites; no claim is made when absent. |
| S6 | Medium | Account export omitted workflow and Forge data. | Added owner-scoped workflows/runs/steps and Forge metadata to export format 4; focused test passes with newly seeded workflow. | Export includes user dataset entries and metadata, not binary model weights (by design). |
| S7 | Low | Returning user visiting `/onboarding` manually could see onboarding again. | Profile check redirects completed users to `/home`. | Needs live authenticated verification. |
| S8 | Low | Product identity doc still showed a long old creator-answer paragraph, conflicting with the exact required string. | Updated doc to exact `I was created by Puneeth Ram.` and documented deterministic enforcement on all aliases. | Public repo source remains public; chat confidentiality does not make public source secret. |
| S9 | Low / test-only | `test_postgres_vector.py` assumed `postgres` role on Windows and failed/hung without pgvector. | Fixture now passes `-U postgres`; module skips cleanly when `vector` extension is absent. | pgvector integration remains unverified because extension is absent. |

Positive security findings rechecked:

- Migration 005 enables RLS on both accounting tables with no anon/authenticated policies; a real non-superuser `NOBYPASSRLS` role sees 0 rows, updates/deletes 0 rows and receives `InsufficientPrivilegeError` on inserts; the owner still reads/updates counters.
- Durable accounting is used when PostgreSQL is configured and fails closed when a reservation cannot be verified; cache keys include user scope; web-search control remains disabled by default (`WEB_SEARCH_ENABLED=false`).
- Direct page fetching is disabled by default and no DNS-rebinding protection is claimed without connection-level IP pinning.
- `TAVILY_API_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, provider keys and `DATABASE_URL` remain backend-only; no `NEXT_PUBLIC_*` secret names exist.
- Memory is off by default and not auto-ingested; Forge API never runs training/downloads weights; no private user tables are read by `training/`.
- Logs and errors were audited for secret/content leakage; no changes introduced secrets.
- RLS migration 004 and route ownership tests cover cross-user/cross-parent isolation, including foreign IDs returning 404/blocked.

Remaining documented risks: authenticated browser flows not live-verified; production Supabase migration status not inspected; CSP still allows inline scripts for Next.js hydration; rate-limit/web-search fallback without `DATABASE_URL` is process-local; public GitHub source limits source confidentiality claims.

---

## D. Database verification

PostgreSQL 16.16 Windows binaries were downloaded from EDB to `/tmp/pg16`, SHA-256 verified against the published checksum, and run as a disposable local cluster on `127.0.0.1:5433` with trust auth and user `postgres` (never production).

Exact results:

| Suite | Command / environment | Result |
| --- | --- | --- |
| PostgreSQL JSONB/RLS | `tests/test_postgres_jsonb.py` on disposable DB | **6 passed** |
| PostgreSQL audio migration 003 | `tests/test_postgres_audio.py` on disposable DB | **6 passed** |
| PostgreSQL Phase 11 migration 004 | `tests/test_postgres_phase11.py` on disposable DB | **4 passed** |
| PostgreSQL web-search accounting migration 005 | `tests/test_postgres_web_search_accounting.py` on disposable DB | **10 passed** |
| PostgreSQL pgvector integration | `tests/test_postgres_vector.py` | **2 skipped** — `vector` extension is not installed in this PostgreSQL installation |
| Combined backend regression with PG env | `ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q -rs` with `TEST_DATABASE_URL` / `TEST_DATABASE_ASYNC_URL` | **714 passed, 3 skipped** |

Coverage verified by the Phase 11 PG suite (`test_postgres_phase11.py`):

- Real migration 004 Up creates all 14 Phase 11 tables, RLS enabled and owner policies using `auth.uid()`, expected columns matching SQLAlchemy models, per-user unique index on `forge_experiments (user_id, run_id)`, idempotent re-Up, Down, and recovery Up.
- Non-superuser `rls_tester` (`NOSUPERUSER NOBYPASSRLS`) two-user isolation: allowed own-row CRUD, denied foreign-row updates/deletes/inserts, cross-parent denials, missing identity sees nothing/writes denied.
- Real FastAPI routes over PostgreSQL: projects/documents, prompt versions, project/global memory, workflows, dataset, experiment, evaluation, artifact promotion, foreign-user 404/no leakage, own-row deletion.
- New account deletion cascade test: `Profile A` deletion removes User A rows and cross-owner rows in all 14 Phase 11 tables while keeping User B's row; deletion job remains incomplete when Supabase auth admin is not configured (does not falsely report completed).

Migration 005 details verified against real PostgreSQL:

- Up, idempotent Up, Down and Up recovery execute successfully; generated `user_key` and conventional primary key work.
- RLS is enabled on `web_search_usage` and `web_search_reservations` with no public policies; non-superuser role cannot read/write; owner can reserve/settle; concurrent reservation, duplicate request IDs, idempotent settlement/rollback, UNKNOWN reconciliation and fail-closed behavior are covered.

Known test warnings (non-failing): one `SAWarning` in `test_application_ownership_with_postgres_routes` when an explicit `workflow_steps` ORM delete is matched after DB cascade ordering removes the row (`expected to delete 1 row(s); 0 were matched`); the workflow deletion still returns 204 and removes the rows. Also one PyMuPDF `fitz` deprecation warning and the existing OCR skip because Tesseract is not installed on the host. The vector suite's 2 skips are the missing pgvector extension; the third skip is host Tesseract.

---

## E. CI verification

**Remote GitHub Actions (verified via public GitHub API on 2026-12-18):**

- Run `50241441594` on `f624c4af6f6a7b936206e9dea19f6143327eb10f` (`phase-11`): `completed`, conclusion `success`.
- All 8 jobs passed: `backend`, `frontend`, `training`, `docker`, `postgres-jsonb`, `postgres-audio`, `postgres-phase11`, `postgres-web-search-accounting`.
- URL: https://github.com/dk0204-tech/EMBERLINE/actions/runs/50241441594
- Vercel commit status for `f624c4a` was previously observed successful; not re-queried via Vercel API in this final pass.

**Local equivalents freshly rerun on 2026-12-18 on the release-closure code tree:**

- `.github/workflows/ci.yml` parsed with PyYAML: valid, exactly the 8 required jobs, python 3.12/node 20 setup, PostgreSQL 16 services/health checks, env validation, Docker build/health/Tesseract, failure propagation, no provider/Tavily secrets in CI.
- `backend`: 714 passed, 3 skipped (all PG suites executed against local PG16; vector skipped for missing extension).
- `frontend`: lint exit 0 (0 errors, 8 pre-existing `_input`/`_init` warnings in `tests/phase11_3.test.tsx`), typecheck exit 0, tests 191 passed / 16 files, production build exit 0.
- `training`: 10 passed, 1 warning (anyio `PytestRemovedIn10Warning`; pytest-asyncio loop-scope warning also printed on stderr).
- PostgreSQL 16 suites: 6 + 6 + 4 + 10 passed; vector 2 skipped (prereq missing).
- Focused release audit: **8 passed**.
- `docker`: **not run locally** — Docker CLI absent. Remote `docker` job passed on `f624c4a` only; the release-closure commits have not run in Docker CI yet.
- `actionlint` is not installed; YAML structure was validated with PyYAML and remote CI previously validated the workflow on `f624c4a`.

**Important:** The release-closure code is committed locally (`4e1621e` through `82a776f`, plus the documentation-closure follow-up commit), but it is not pushed. Remote CI has NOT run on the new commit; authorized push of `phase-10-multimodal-runtime` and a fresh 8/8 run are required before claiming CI verification for the release code.

---

## F. Browser QA

**Authenticated QA: BLOCKED.**

No dedicated test Supabase project credentials or disposable confirmed test account/inbox exist locally (`frontend/.env.local` Supabase values empty; no `backend/.env`; no test-user session). Therefore these flows were **not** run in a real authenticated browser session:

- sign-up, email confirmation, login, logout, password recovery/reset, session refresh, protected route redirects with live cookies;
- authenticated screens: onboarding, dashboard, projects/project detail, Knowledge Library, Prompt Studio, Workflow Studio, Memory, Account settings, Model Forge, modals;
- authenticated desktop/tablet/mobile visual and interaction checks and authenticated screenshots.

**Safe unauthenticated/local checks completed:**

- Started local backend (`uvicorn app.main:app` on `127.0.0.1:8000`, `ALLOW_GUEST=true`, no provider/Tavily keys) and production frontend (`next start` on `127.0.0.1:3000`) after `npm run build`.
- Verified local `/health/live` → `200 {"status":"ok"}`; `/health/ready` → `503` degraded (`database_not_configured`, `ocr_unavailable`, `inference_not_configured`, etc., expected without DB/keys/Tesseract); `/api/v1/config/public` → `auth_enabled:false`, `web_search.enabled:false`, `guest_mode:true`, product creator `Puneeth Ram`, no secrets.
- Used real Chrome headless via CDP `Emulation.setDeviceMetricsOverride` (not window-size alone) at:
  - **Mobile 390×844**, **tablet 768×1024**, **desktop 1440×900**.
- Pages checked and compared visually/with DOM metrics:
  - `/` landing (desktop/tablet/mobile), `/sign-in` (desktop/tablet/mobile), `/chat` guest (desktop/mobile), `/privacy` (desktop), `/home` unauthenticated (desktop).
- Metrics: every tested page reported `document.documentElement.scrollWidth === window.innerWidth` at 390, 768 and 1440 (no horizontal overflow). True mobile CDP screenshots showed no clipping; earlier `--window-size=390,844` clipping was confirmed to be a Chrome headless window-size artifact, not a layout overflow.
- Visual findings: landing hero and visuals render; sign-in clearly states “Authentication is not configured” with no fake session/data; guest chat shows unconfigured cloud-model notice, local `dk_delta` recommendation, disabled/unconfigured Search Web note and guest-mode sidebar; privacy notice readable; `/home` unauthenticated shows “This workspace needs authentication. … no data is shown.” No authenticated user data or secrets were exposed.
- Temporary screenshots/profiles were reviewed and deleted from the system temp folder (none added to the repository). No authenticated screenshots were captured or claimed.

---

## G. Deployment verification

### Vercel (frontend)

- **Not live-verified** in this final pass: no Vercel CLI/token/dashboard access.
- Previous public check showed Vercel commit status success on `f624c4a`; this does not prove production contains the release-closure code.
- Local production build (`npm run build`) passed; 23 routes compiled including all Phase 11 protected routes and proxy.

### Render (backend)

- **Not live-verified**: no Render CLI/token/dashboard access; `https://emberline-api.onrender.com` production health/version freshness was not checked.
- Static audit of `render.yaml` passed: Docker backend, `/health/live` health check, required/optional env declarations, `WEB_SEARCH_ENABLED` value `"false"` default, no Tavily key required to start.
- Local `/health/live` 200; local `/health/ready` 503 degraded as expected with no optional services configured; `/api/v1/config/public` contains no secrets.

### Supabase (database/auth/storage)

- **Not live-verified / no production changes**: no Supabase CLI, project credentials, service-role key or dashboard access; production migration state unknown; migration 005 was not applied to production.
- Local disposable PostgreSQL 16.16 verified migrations/RLS (including 005 with real non-superuser role) as listed in section D.
- Live Supabase Auth (email confirmation, recovery, session refresh, logout) remains blocked by missing dedicated test project credentials. No production user data or credentials were touched.

---

## H. Regression results

Exact commands and final results (2026-12-18, Windows Git Bash, Python 3.14.5, Node v26.13.1, npm 11.20, Next.js 16.5.1):

```bash
# Backend full regression with disposable PG16
cd backend
export PATH="/tmp/pg16/pgsql/bin:$PATH"
export TEST_DATABASE_URL="postgresql://postgres:postgres@127.0.0.1:5433/emberline_full"
export TEST_DATABASE_ASYNC_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/emberline_full"
ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q -rs
# 714 passed, 3 skipped, 2 warnings (78.51s)

# Focused release audit (final wording)
ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q tests/test_phase11_4_release_audit.py
# 8 passed

# Training
cd ../training
PYTHONPATH=.:../backend python -m pytest -o addopts="" -q
# 10 passed, 1 warning

# Frontend final
cd ../frontend
npm run lint       # exit 0, 8 pre-existing warnings (_input/_init in tests/phase11_3.test.tsx)
npm run typecheck  # exit 0 (tsc --noEmit)
npm run test -- --run  # 16 files, 191 tests passed
npm run build      # exit 0, all routes compiled
```

Skips in backend full run: `tests/test_ocr.py:79` (Tesseract binary not installed on host) and `tests/test_postgres_vector.py:148,163` (pgvector `vector` extension absent). Warnings: PyMuPDF `fitz` FutureWarning; one ORM `SAWarning` on workflow_steps expected 1 row deleted / 0 matched after DB cascade ordering (test passes, route deletion succeeds).

---

## I. Git state

- **Branch:** `phase-10-multimodal-runtime`
- **Branch:** `phase-10-multimodal-runtime`
- **Baseline HEAD before release closure:** `f624c4af6f6a7b936206e9dea19f6143327eb10f` (`phase-11`); remote `origin/phase-10-multimodal-runtime` still points here.
- **Local release-closure commits (not pushed):**
  1. `4e1621e` — `fix(identity): answer Emberline creator questions deterministically on all aliases`
  2. `581bfd8` — `fix(workspace): harden account deletion/export, onboarding, memory and retrieval honesty`
  3. `ddc52d6` — `test(phase11): cover creator bypass, account cascades, RLS role isolation and vector fixture portability`
  4. `7ddf46f` — `docs: complete Phase 11 release documentation, checklist and verification evidence`
  5. `82a776f` — `Merge main into phase-10-multimodal-runtime (keep feature tree)` (parents `7ddf46f` and `39d55f9`; tree `20a3aff0d80af2ac111be45beaadfcf33c6702c9` equals the pre-merge HEAD tree). The documentation-closure follow-up commit records this final state before push.
- **Main / origin/main:** `39d55f9ac84b04de139c35bf308b9adff5711c13`.
- **Proven tree relationship:** `main^{tree}` = `3f13167^{tree}` = `6353245fbc9ac6bdb10e136c59fbc3fa34eadb2a`; `git diff --quiet 3f13167 main` exit 0; `3f13167` is an ancestor of the feature branch; `39d55f9` was the only main-only commit and adds no content beyond `3f13167`. The merge was therefore safe and did not discard main work. After the merge, `main` is an ancestor of the branch.
- **Working tree / secrets:** clean at merge; `git diff --check` exit 0; no secrets, `.env` files, generated build output, DB files, weights or temporary artifacts staged or committed.
- **PR #1:** remote PR still reports head `f624c4a`, base `39d55f9`, `mergeable: false`, `mergeable_state: dirty` until the local release commits are pushed. The local merge commit `82a776f` resolves the unrelated-history conflict without reset, rebase or force push. PR #1 was not merged.
- **Backup:** `/tmp/emberline_phase11_final_backup/` contains `HEAD.txt`, `branch.txt`, `status.txt`, `repo_features.bundle`, `tracked_files.tar.gz`, initial `worktree.patch`, `final_worktree.patch`, copied release reports and `pre_merge_features.bundle` (all four closure commits before the merge).
- **Merge proof and commands executed locally:**
  ```bash
  test "$(git rev-parse main^{tree})" = "$(git rev-parse 3f13167^{tree})"  # true
  git diff --quiet 3f13167 main                                           # true: no content difference
  git merge-base --is-ancestor 3f13167 HEAD                               # true
  git merge --no-commit --no-ff -s ours main
  # inspected: staged tree == pre-merge HEAD tree; git diff --cached main --stat showed feature work only
  git commit -m "Merge main into phase-10-multimodal-runtime (keep feature tree)"
  ```
- **Authorization boundary:** only `git push origin phase-10-multimodal-runtime` remains, after explicit authorization. Do not push `main`, merge PR #1, deploy production or apply production migrations automatically.

### Executed logical commit plan

1. `4e1621e` — identity code: `backend/app/services/product_identity.py`, `backend/app/api/routes/chat.py`, `frontend/lib/brand.ts`, `frontend/hooks/useChat.ts`
2. `581bfd8` — workspace code: `backend/app/api/routes/account.py`, `backend/app/services/workflows.py`, `frontend/components/workspace/OnboardingFlow.tsx`, `frontend/components/memory/MemoryWorkspace.tsx`, `frontend/components/library/LibraryWorkspace.tsx`, `frontend/components/workflows/WorkflowStudio.tsx`
3. `ddc52d6` — tests: `backend/tests/test_phase11_4_release_audit.py`, `backend/tests/test_phase11.py`, `backend/tests/test_postgres_phase11.py`, `backend/tests/test_postgres_web_search_accounting.py`, `backend/tests/test_postgres_vector.py`, `frontend/tests/phase11_3.test.tsx`
4. `7ddf46f` — docs: `README.md`, `docs/ARCHITECTURE.md`, `docs/DEPLOYMENT.md`, `docs/PHASE11_2_AUTH_QA.md`, `docs/PRODUCT_IDENTITY.md`, `docs/SECURITY.md`, `docs/TESTING.md`, `docs/WEB_INTELLIGENCE.md`, `PHASE_11_FINAL_REPORT.md`, `docs/RELEASE_CHECKLIST.md`, `docs/PHASE11_VERIFICATION.md`
5. `82a776f` — merge commit keeping the feature tree
6. Documentation-closure follow-up commit — records final commit hashes and clean-tree evidence before push; no runtime code change.

---

## J. Remaining blockers

| Blocker | What is missing | Why it matters | Who must act | Exact next action |
| --- | --- | --- | --- | --- |
| Authenticated browser QA / live Supabase auth | Dedicated **test** Supabase project URL, anon key, service-role key (backend only), session-pooler `DATABASE_URL`; disposable confirmed test user or readable test inbox; ignored local `.env.local` and `backend/.env`. | Mandatory release QA of sign-up/confirm/login/logout/recovery/reset/session refresh/protected routes and all authenticated workspace screens is not done; mocks are not live proof. | Repo owner/operator with access to a disposable test Supabase project. | Follow `docs/PHASE11_2_AUTH_QA.md`: create/use test project, apply baseline + migrations 001–005 to test DB only, configure redirect URLs/SMTP or test inbox, export local env vars (never paste secrets in chat/commits), run flows at 1440×900, 768×1024, 390×844 via CDP, capture screenshots, record status codes. |
| Fresh CI on release-closure commits | Authorized push of local commits `4e1621e`..`82a776f` plus the documentation-closure commit; fresh GitHub Actions run. | Remote CI 8/8 applies only to baseline `f624c4a`; release-closure code is not pushed. All 8 jobs on the pushed SHA are required before release. | Repo owner/authorized operator. | Push `phase-10-multimodal-runtime` only after explicit authorization; verify the new 8/8 run is for the pushed commit. Do not push `main`. |
| PR #1 dirty merge state | Authorized push of the local merge commit `82a776f`; verify PR mergeability after push. | Remote PR still reports head `f624c4a` and dirty state; local history now contains `main` via `82a776f` (tree identical to pre-merge HEAD). | Repo owner/authorized operator. | After authorization, push `phase-10-multimodal-runtime` and verify PR #1 reports mergeable; do not merge PR #1 automatically. Do not reset/rebase/force push. |
| Local Docker image build | Docker CLI/daemon absent on this machine; release-closure commits not yet in Docker CI. | Local Docker build/container `/health/live` and in-image `tesseract --version` are not verified locally for the closure commits. | Operator with Docker or authorized CI run. | Run `docker build -t emberline-api backend`, start with `ALLOW_GUEST=true`, check `/health/live`, run `tesseract --version`; or rely on the authorized CI `docker` job after push. |
| Live Tavily/provider verification | No `TAVILY_API_KEY`/provider keys or paid-call authorization; web search stays off by default. | Live search/citations and real provider behavior are unverified; automated tests are mocked only. | Repo owner/operator with approved keys. | After explicit authorization set server-only `TAVILY_API_KEY` and `WEB_SEARCH_ENABLED=true` in a test environment, perform a small manual query, verify citations/quota/accounting, restore desired default-off state. Do not enable paid calls in CI or commit keys. |
| Live deployment and production migration verification | Vercel/Render/Supabase tokens/CLI/dashboard access; production migration 005 status unknown. | Static config and local PostgreSQL verification do not prove production is running the final code or has migration 005 applied. | Repo owner/operator. | Back up production DB, apply migrations 001–005 in order through Supabase SQL/CLI with approval, verify RLS/Table Editor, check Render `/health/live` + `/api/v1/config/public` and Vercel deployment SHA after authorized deploy. Never expose service-role credentials client-side. |
| pgvector integration (optional) | PostgreSQL `vector` extension not installed in local PostgreSQL 16.16. | Vector-native integration tests are skipped; JSONB embedding and lexical retrieval are tested separately. | Operator/CI environment with pgvector installed. | Run `tests/test_postgres_vector.py` on PostgreSQL 16 with pgvector available if pgvector support is required; otherwise document the optional skip. |

No action should use production database credentials for destructive testing or commit/push secrets.

---

## K. Final feature matrix

| Feature / area | IMPLEMENTED | LOCALLY TESTED | CI VERIFIED | LIVE VERIFIED | BLOCKED |
| --- | --- | --- | --- | --- | --- |
| Supabase Auth integration, redirects, protected routes, session helpers | Yes | Yes (mock/unit + unauth UI states) | Yes on `f624c4a` | No | Live auth flows + authenticated browser QA blocked |
| Onboarding/profile/dashboard | Yes (incl. returning-user redirect) | Yes (unit; new redirect not live) | Core on `f624c4a`; redirect in local closure commits (CI pending) | No | Authenticated UI blocked |
| Projects & Knowledge Library | Yes (owner-scoped; honest lexical/optional semantic labels) | Yes (SQLite + PG route tests) | Core on `f624c4a`; label in local closure commits (CI pending) | No | Authenticated UI blocked |
| Prompt Studio | Yes | Yes | Yes on `f624c4a` | No | Authenticated UI blocked |
| Workflow Studio (leases, recovery, cancel, retention, retry disclosure) | Yes | Yes (SQLite/PG recovery tests) | Core on `f624c4a`; retry wording in local closure commits (CI pending) | No | Live provider cancellation; authenticated UI; exactly-once not claimed |
| User-controlled Memory | Yes (off by default, consent, CRUD; starts disabled/loading) | Yes | Core on `f624c4a`; UI state in local closure commits (CI pending) | No | Authenticated UI blocked |
| Model Forge (validation, registry, promotion gate, isolated training tooling) | Yes (metadata only; external training) | Yes (backend + training safety/tooling) | Yes on `f624c4a` | No | No training/GPU/weight download run (not authorized) |
| Web Intelligence / Tavily adapters + SSRF + default-off | Yes | Yes (mocked providers; PG16 accounting 10 tests; real-role RLS) | Core on `f624c4a`; RLS test in local closure commits (CI pending) | No | Live Tavily/provider calls; direct fetch disabled; DNS rebinding not claimed |
| Durable web-search accounting / migration 005 | Yes | Yes (PostgreSQL 16.16 Up/Up/Down/Up, concurrency, RLS) | On `f624c4a`; added role test + fixture fixes in local closure commits (CI pending) | No | Production migration not applied/verified |
| Creator identity deterministic (all variants) | Yes (server + local `dk_delta`) | Yes (expanded audit 8 tests; frontend 191 tests) | Baseline on `f624c4a`; expanded variants/local handler in local closure commits (CI pending) | No | Final CI pending |
| Model aliases/upstream provenance (`dk_alpha`..`dk_delta`) | Yes (Google/OpenAI/Alibaba Qwen mapping) | Yes | Yes on `f624c4a` | No | Live provider calls unverified |
| PostgreSQL migrations 001–004 schema/RLS/Up/Down | Yes | Yes (JSONB 6, audio 6, Phase11 4 passed) | Yes on `f624c4a` | No | Production DB state not inspected |
| PostgreSQL migration 005 accounting/RLS | Yes | Yes (10 passed incl. real non-superuser RLS) | Yes on `f624c4a` | No | Production migration not applied |
| Account export format 4 (incl. workflows/Forge metadata) | Yes | Yes (focused test passed) | Local closure commits (CI pending) | No | Fresh CI pending; authenticated UI blocked |
| Account deletion (explicit workflows + profile cascades) | Yes | Yes (new PG cascade test 4th test passed) | Core on `f624c4a`; cascade test in local closure commits (CI pending) | No | Live Supabase admin deletion unverified |
| CI pipeline (8 jobs) | Yes | YAML parsed; local equivalents pass | **Yes on `f624c4a` (run 50241441594)** | N/A | Local closure commits ready; authorized push + fresh CI pending |
| Docker backend image | Yes | No local Docker | Yes on `f624c4a` | No | Local Docker CLI absent; closure commits not yet in Docker CI |
| Frontend lint/typecheck/tests/build | Yes | Yes (lint 0 errors/8 warnings; 191 tests; build clean) | Yes on `f624c4a` | No | Deployment freshness unverified |
| Training safety/tooling tests | Yes | Yes (10 passed) | Yes on `f624c4a` | No | Live GPU training not authorized |
| Deployment config (Vercel/Render/Supabase) | Yes | Static audit + local health checks | Config included on `f624c4a` | No | Live deployments/production migration blocked by missing access/authorization |
| Authenticated browser QA | N/A | Unauthenticated/public checks done | N/A | No | **BLOCKED — test Supabase credentials/session missing** |
