# EMBERLINE — PHASE 11.1 PRE-COMMIT AUDIT REPORT

Date: 2026-12-17
Branch: `phase-10-multimodal-runtime`
HEAD: `4362962` — "Add workspace, auth, and Model Forge features"
Original baseline: `687b07e`
Verdict: **NOT READY** for production deployment (ready to push for CI verification after review).

No commit, push, merge, deployment, production data change, real training or paid provider request was made. All user work was preserved.

## 1. Git status and branch

- Branch: `phase-10-multimodal-runtime`, tracking `origin/phase-10-multimodal-runtime` at `4362962`.
- HEAD: `4362962157ab2dad9b10685b588f0914d05e18a4`.
- Divergence from `main` (`39d55f9`): `main` is 1 behind and branch is 4 ahead (`1\t4`).
- Working tree: 25 tracked files modified (plus docs/test edits from this audit) and Phase 11 workspace pages/components, tests, docs and training files untracked. Nothing was reset, stashed, discarded or committed.
- No production credentials or production data were used.

## 2. Commit inventory

- `4362962` contains 72 files, 10,586 insertions, 36 deletions. All files are related to Phase 11 backend APIs/services/schema/migration, auth pages/proxy/supabase server client, training Forge tooling, and supporting chat/conversation integration.
- No accidental unrelated file was found in the commit.
- The commit is a **partial** Phase 11 implementation: workspace pages/components (`home`, `projects`, `prompts`, `workflows`, `memory`, `library`, `forge`, `account`, `onboarding`), frontend tests, training tests/README, Phase 11 docs/report and the audit fixes below are still uncommitted.
- Commit and working tree together form one coherent Phase 11 implementation, but they are not yet one clean commit. Do not create a new commit until the CI PostgreSQL job and remaining checks are reviewed.

## 3. Migration and RLS results

- Migration file: `backend/migrations/004_phase11_workspace.sql`.
- Static review: 14 tables created with RLS enabled; one `FOR ALL` owner policy per table using `auth.uid()`. Policies require both row ownership and referenced parent ownership for `project_documents`, `memory_entries`, `workflow_runs`, `forge_experiments`, `forge_evaluations` and `forge_artifacts`.
- Fixed policy gaps: previous policies checked only `user_id`; a user could reference a foreign project/document/workflow/dataset/experiment/evaluation. Parent ownership checks were added.
- Fixed `forge_experiments.run_id`: removed global uniqueness and added unique index `uq_forge_experiments_user_run (user_id, run_id)`, so two users can use the same run id.
- **Not executed locally:** no Docker, `psql`, `pg_ctl` or local PostgreSQL is installed. SQLite and static migration parsing are not PostgreSQL RLS verification.
- Added `backend/tests/test_postgres_phase11.py` (3 tests) and CI job `postgres-phase11` using `postgres:16`. The tests run migration 004 Up against a baseline schema, verify all 14 tables/columns/RLS/index, re-apply Up, run Down, recover with Up, then exercise a non-superuser `NOBYPASSRLS` role `rls_tester` for SELECT/UPDATE/DELETE/INSERT allowed and denied operations on all 14 tables, and run FastAPI ownership checks over real PostgreSQL sessions.
- Local result: 3 tests collected and **skipped** because `TEST_DATABASE_URL` is not set. The CI job has not run yet.

## 4. Authentication security results

- Supabase Auth remains the only provider. Versions installed: Next.js 16.5.1, `@supabase/ssr` 0.5.2, `@supabase/supabase-js` 2.120.0; compatible peer range and `getAll`/`setAll` cookie API.
- Browser and server clients use only `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY`. Bundle scan of `frontend/.next/static` found no service-role identifiers. Backend uses its own env for token verification and `/auth/v1/user`; token cache TTL 60 s.
- `frontend/proxy.ts` refreshes cookies with `@supabase/ssr`, redirects unauthenticated users away from protected paths to `/sign-in?next=...`, redirects signed-in users away from auth pages using the redirect allowlist, and leaves `/chat` and auth pages accessible. Missing config returns next without faking a session.
- Backend independently verifies bearer tokens with Supabase Auth for protected routes; invalid/missing token returns 401. Guest chat uses optional auth only where allowed.
- Hostile `next` URLs are rejected by `lib/auth/redirect.ts` allowlist tests (external, protocol-relative, backslashes, control characters, credentials, unknown paths).
- OTP callback hardening applied: `/auth/callback` and `/auth/confirm` now allow only `signup`, `invite`, `magiclink`, `recovery`, `email_change`, `email` types before calling `verifyOtp`; unknown types redirect with `auth_callback_failed`. PKCE `code` exchange, recovery redirect to `/reset-password`, generic errors and safe redirects are covered by 8 new route tests.
- Logout: client `signOut()` clears Supabase browser session; `POST /auth/sign-out` calls server `supabase.auth.signOut()` and redirects to `/sign-in?signed_out=1`. Live cookie clearing was not verified.
- **Live verification unavailable:** no configured Supabase credentials. Mock/unit tests do not prove live sign-in, email confirmation, OAuth, password reset, session refresh or logout. No second auth provider was added and no packages were upgraded.

## 5. Workflow execution and cancellation results

- Maximum steps: 8 (`MAX_WORKFLOW_STEPS`), enforced at schema create/update. Dependency validation rejects invalid `input_from` indices and cycles/invalid dependencies.
- **Fixed:** workflow steps now require an explicit model in backend validation and at run start (`workflow_model_required`); UI new/template/blank steps select the first available model and require a model per step. No hidden server-default model execution.
- Steps store and send text instructions only. No shell command execution and no arbitrary URL fetching code exists in workflow execution. Execution uses the user-selected model through the model router; explicit cloud model selection can incur provider usage, which is user-visible.
- Ownership: all workflow, step, run and cancel routes scope by `user_id`; foreign workflows/runs return 404. RLS policies require workflow owner and run user match. Step data belongs to the run/workflow owner.
- **Fixed cross-worker cancellation:** execution starts a DB watcher polling every 0.2 s for `cancel_requested`, deleted run, or terminal status, and races stream iteration against the local cancel event. A cancel request served by another worker sets the persisted flag; a live execution worker sees it. A test simulates a remote cancel by setting `cancel_requested` directly in the database without the in-process event.
- Limits (not claimed as solved): if the execution worker restarts or a Render instance spins down, the background task is lost and the run remains queued/running in the database; there is no resumption or startup cleanup job. Cancelling a stream closes the client task/iterator but cannot guarantee the upstream paid provider stops billing immediately. Two cancel requests set the same flag/event and are idempotent (no duplicate side effects); live provider cancellation was not tested with real keys.
- Retention/privacy: workflow inputs, step inputs/outputs and final output are stored in PostgreSQL until workflow/account deletion; there is no automatic TTL purge. Provider retention follows the selected provider. Account deletion cascades workflow rows.

## 6. Model Forge security and integrity results

- Artifact URI handling: **fixed** with `artifact_uri_valid()`. Allowed schemes are `s3://`, `gs://`, `https://` and `local://artifacts/...`. Rejects credentials, whitespace, backslashes, control chars, query/fragment on local paths, and `..` traversal. The backend never fetches artifact URIs; they are metadata only.
- Training paths: **fixed** with `validate_run_id()` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$`, no `..`) and `ensure_within()` containment. Exports, live evaluation adapters, artifact registration, report output and dataset directories must stay in approved `training/` directories. Local artifact registration produces `local://artifacts/<relative>` metadata.
- Model downloads: **fixed** training SFT/live evaluation to pass `trust_remote_code=False`; live evaluation requires a base model in the verified registry, matching revision, and adapter inside `training/artifacts`.
- Dataset licensing: required source and known licence or confirmed custom licence; validation covered by tests. PII findings are stored in `quality_report` and returned in API payloads; redaction is optional. Dataset `content_hash` verified equal to `dataset_hash(entries)` in tests.
- Lineage: **fixed** so artifact lineage is derived only from the owned experiment; client-supplied lineage values cannot forge `run_id`, training method or dataset hash. Artifact registration rejects base model/revision mismatch with the linked experiment; evaluation registration rejects curated identity candidates and base model mismatch; evaluations from another experiment are rejected.
- Promotion gate: requires valid artifact URI, verified licence, completed owned experiment matching base model/revision and lineage, completed owned evaluation linked to the same experiment/base model, no critical regressions, compatible inference format and complete model card. Incomplete evaluations/experiments block promotion (409).
- Curated `dk_*` identities cannot be overwritten by candidate identities (`curated_identity_protected`).
- State distinction: artifacts are **REGISTERED** when created, **VALIDATED** when `validation_state` is set to validated by declared metadata/registration, **EVALUATED** when linked to a completed evaluation, and **PROMOTED** when promotion succeeds. **RUNTIME VERIFIED** is not implemented: artifact payloads return `runtime_verified: false` and UI labels now say declared/not runtime-verified and metadata only. Promotion records metadata and does not deploy, load or execute a model.
- No real artifact was loaded, downloaded or promoted outside synthetic API tests. Promotion gate tests are synthetic metadata tests.

## 7. Training dependency compatibility

- Pins (`training/requirements/train.txt`, `training/pyproject.toml`): `unsloth==2026.12.9`, `torch==2.7.0`, `transformers==4.57.6`, `trl==0.22.2`, `peft==0.18.0`, `datasets==3.6.0`, `accelerate==1.9.0`, `bitsandbytes==0.46.1`; project requires Python `>=3.10,<3.13`.
- Safe metadata checks (PyPI metadata, no install): `unsloth 2026.12.9` requires Python `>=3.9,<3.15` and torch `>=2.4,<2.15` (pin torch 2.7.0 satisfies); `torch 2.7.0` requires Python `>=3.9`; `transformers 4.57.6` requires `huggingface-hub >=0.34,<1.0`; `trl 0.22.2` requires `transformers >=4.55`, `accelerate >=1.4`, `datasets >=3.0`; `bitsandbytes 0.46.1` requires torch `>=2.2,<3`; `peft 0.18.0` / `accelerate 1.9.0` / `datasets 3.6.0` are resolvable with these ranges. `unsloth 2026.12.10` exists but 2026.12.9 remains available; pin unchanged.
- Host is Python 3.14, outside `<3.13`, and has no CUDA GPU. No GPU stack was installed, no weights downloaded and no training started. Training stays isolated from backend requirements/Docker.
- A resolver install on the target Python 3.10–3.12 GPU host is still required before claiming runtime compatibility.

## 8. Browser visual QA

- Tool: real Google Chrome 159 headless through Chrome DevTools Protocol, plus screenshots. No Playwright cache exists; screenshots are in system temp, not the repo.
- Built production app without Supabase env: verified explicit "Accounts not configured" state on protected routes (`home`, `projects`, `prompts`, `workflows`, `memory`, `library`, `forge`), sign-in explicit "Authentication is not configured" state, and guest chat `/chat` empty workspace state at desktop 1440×900 and true mobile 390×844 (no horizontal overflow, `scrollWidth=390`).
- Dev app with non-secret placeholder Supabase public env: visually checked sign-in, sign-up, forgot-password, reset-password (no recovery session state) and verify-email forms at desktop; sign-in/sign-up at true mobile 390×844.
- Keyboard/form checks via CDP: Tab order reached brand link → email → password → Forgot password → Sign in → Create account; submit button focus shows a visible solid 2px outline; empty submit shows inline field errors and `aria-invalid=true`; invalid email shows error; password visibility button toggles `type=password/text` and updates label; mobile sign-up error state has no horizontal overflow (`scrollWidth=390`).
- Not viewed: authenticated workspace screens (onboarding, dashboard, projects, prompt studio, workflow studio, memory, library, Model Forge), populated data states and modals, because no valid Supabase session or credentials exist. No live sign-in, form error from Supabase, or real email/OAuth flow was verified. HTTP 200 checks were not counted as visual QA.

## 9. All test totals

Commands run 2026-12-17:

- Backend: `python -m pytest --disable-warnings` → **482 passed, 18 skipped**, 1 warning (18 skips include 3 Phase 11 PostgreSQL tests requiring `TEST_DATABASE_URL`).
- Frontend: `npx vitest run` → **15 files, 175 tests passed**. `npm run lint` exit 0. `npm run typecheck` exit 0. `npm run build` exit 0.
- Training: `python -m pytest -q` → **10 passed**, 1 warning (pytest-asyncio loop scope warning).
- PostgreSQL Phase 11: 3 collected, **3 skipped locally**; not executed locally. CI job added but not run.
- Docker CI job: not run locally (Docker unavailable).
- Frontend production bundle scan: no service-role identifiers found.
- No existing test assertions were removed or weakened; 8 Phase 11 integr tests, 3 training safety tests, 8 route tests and expanded workflow tests were added.

## 10. Files corrected

Audit fixes:
- `backend/migrations/004_phase11_workspace.sql` — parent-owner RLS policies; per-user unique run index.
- `backend/app/database/models.py` — per-user unique index for Forge experiment run id.
- `backend/app/services/forge.py` — artifact URI validation; hardened metadata-only promotion gate with owned experiment/evaluation context.
- `backend/app/schemas/phase11.py` — URI and git revision validators.
- `backend/app/api/routes/forge.py` — user-scoped experiment lookup, 409 on duplicate run id, evaluation/curated/base checks, lineage derivation, gate context, `runtime_verified: false`.
- `backend/app/services/workflows.py`, `backend/app/api/routes/workflows.py` — required explicit model; persisted cancel watcher and provider stream cancellation.
- `training/forge_kit/runs.py`, `training/scripts/forge.py`, `training/forge_kit/evaluate.py`, `training/scripts/train_sft.py` — run id/path containment, registry-only live evaluation, `trust_remote_code=False`, Unsloth tuple fix.
- `frontend/app/auth/callback/route.ts`, `frontend/app/auth/confirm/route.ts` — OTP type allowlist.
- `frontend/components/workflows/WorkflowStudio.tsx`, `frontend/components/forge/ForgeWorkspace.tsx`, `frontend/lib/phase11.ts` — explicit model selection; metadata-only/not-runtime-verified labels and URI guidance.
- `frontend/tests/phase11-auth-routes.test.ts`, `training/tests/test_forge_safety.py`, `backend/tests/test_phase11_integrity.py`, `backend/tests/test_postgres_phase11.py`, `backend/tests/test_phase11.py` — audit coverage.
- `.github/workflows/ci.yml` — `postgres-phase11` PostgreSQL 16 job.
- `docs/SECURITY.md`, `docs/TESTING.md`, `docs/DEPLOYMENT.md`, `EMBERLINE_PHASE_11_REPORT.md`, `EMBERLINE_PHASE_11_1_AUDIT_REPORT.md` — audit findings, limits and test instructions.

## 11. Remaining blockers

1. `postgres-phase11` CI job has not run yet; migration 004 Up/Down/Up and RLS are not executed against PostgreSQL. Run CI or a disposable PostgreSQL 16 database and require all 3 tests to pass.
2. Live Supabase auth is unverified: no configured project credentials, no live sign-in/sign-up/email confirmation/password reset/OAuth/session refresh/logout check.
3. Authenticated workspace browser QA is incomplete: onboarding, dashboard, projects, Prompt Studio, Workflow Studio, Memory, Library, Model Forge and modals were not viewed with a real session.
4. Workflow cancellation survives a cross-worker request while the execution worker is alive, but not server restart/Render spin-down; interrupted runs need an explicit stale-run cleanup/resume policy. Live paid-provider cancellation is unverified.
5. No automatic workflow retention/TTL purge; inputs/outputs persist until deletion.
6. Training stack compatibility and Unsloth/GPU training were not resolver-installed or run; no candidate model exists. Docker build was not run locally (CI job exists).
7. Full commit is partial; concurrency/working-tree files must be reviewed and committed by the user as one coherent Phase 11 change before deployment.

## 12. Production deployment readiness

**NOT READY.** The code fixes and local test suite pass, and the CI PostgreSQL Phase 11 job is prepared, but production deployment requires: a green `postgres-phase11` CI run, live Supabase auth verification with real (non-production test) credentials, real-browser QA of authenticated workspace screens/modals, resolution or acceptance of workflow restart/spin-down and retention behavior, and a final reviewed commit. Do not deploy this working tree yet.
