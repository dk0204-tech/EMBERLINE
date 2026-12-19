# Security

Emberline is designed as an internet-facing product. This document states what the code enforces and what still depends on deployment configuration or credentials.

## Trust boundaries

- Browser: untrusted input, holds only the Supabase anon key and the user's access token.
- FastAPI backend: trusted code, holds all provider keys, the service-role key and the database URL.
- Supabase: authentication, PostgreSQL with RLS, private Storage.

The backend never trusts a client-supplied user ID. Ownership comes from the verified Supabase access token (`GET /auth/v1/user`).

## Authentication and authorization

- Every account route uses `user_required`; guest access is explicit through `ALLOW_GUEST`.
- Conversations, documents and images are queried by `user_id` and checked again on read/write.
- Image storage paths must start with the authenticated user's ID (`SupabaseStorage.owned_path`). `..` segments are rejected.
- RLS policies in `supabase/migrations/0001_init.sql`, `0002_phase2.sql` and `backend/migrations/001`–`005` protect direct database and Storage access; migration 005 server-owned accounting tables are default-deny with no anon/authenticated policies.
- Account deletion explicitly removes workflow runs/steps and workflows, removes the profile (cascading conversations, messages, documents, chunks, images, preferences, usage and Phase 11 rows via foreign keys), attempts to delete each stored image, then calls the Supabase admin API to delete the auth user when the service role is configured. Deletion never reports `completed` while Storage or Auth cleanup is outstanding.
- Account export returns only rows owned by the caller and (format version 4) includes workspace, projects, prompts, memory, training-free Forge metadata and workflow definitions/runs/steps.

## Uploads

- Size limit: `MAX_UPLOAD_MB` (default 10 MB), enforced while reading.
- Real type detection from magic bytes, not the extension.
- PDF page limit (`MAX_PDF_PAGES`), image pixel limit (`MAX_IMAGE_PIXELS`), document character limit, chunk limit and OCR timeout.
- Unsupported types return a stable error code; files are processed in memory and temporary pages are closed.
- SVG is not accepted; images are re-encoded or converted to PNG where needed.

## Rate limits and concurrency

- Durable counters live in PostgreSQL (`rate_counters`) with atomic upsert. They survive restarts and are shared across Render instances.
- Without a database, an in-process fallback is used and the limitation is documented.
- IP addresses are hashed with a server salt before use as a counter key.
- Per-user image generation slots are stored in the same table with an expiry; a second concurrent request returns `429`.
- Provider and upload quotas map to safe error messages; credentials and response bodies are never returned.

## Prompt injection and content

- Extracted document text is wrapped as untrusted reference material. The system prompt says not to follow instructions inside documents.
- Document retrieval is scoped to owned documents. A foreign document ID produces no content.
- Answers cite filename and page when using stored documents; missing retrieval is labelled rather than invented.
- Markdown rendering does not enable raw HTML. Links get `rel="noopener noreferrer nofollow"` and open in a new tab.
- React escapes message text; code blocks are rendered by a syntax highlighter, not `dangerouslySetInnerHTML`.

## HTTP and browser hardening

- CORS is an explicit origin allowlist with credentials and a limited method/header set.
- API responses carry `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and `Permissions-Policy`.
- Next.js sets a page CSP, `poweredByHeader: false`, COOP and the same baseline headers.
- The page CSP allows inline scripts because Next.js requires them for hydration; it does not allow third-party script origins. Review and tighten this if you add a nonce-based setup.
- Every request gets an `X-Request-ID`; logs record method, path, status, duration and request ID only.
- Request bodies above 13 MB are rejected before routing.

## Secrets

- All provider keys, the Supabase service-role key and `DATABASE_URL` live in the backend environment.
- `.env.example` files contain placeholders only. Real `.env` files are gitignored.
- Never place a provider key or the service-role key in Vercel or any `NEXT_PUBLIC_*` variable.
- Logs do not include authorization headers, prompts, document contents or provider response bodies.

## Logging and errors

- Client error shape: `{"error": {"code": "...", "message": "..."}}`.
- Provider failures are logged with status and a short body excerpt server-side, then replaced with a safe message.
- Unexpected exceptions log a stack trace server-side and return `internal_error`.

## Dependency and secret checks

The CI workflow runs backend tests, `pip-audit`, frontend lint/typecheck/tests/build, `npm audit --audit-level=high` and a Docker build. Add a secret scanner (for example gitleaks) to the repository settings or CI if your organisation requires it; the codebase contains no secrets.

## Retention

- Generated images remain until the user deletes them or the account.
- Workflow inputs, step outputs and final outputs are stored in `workflow_runs` / `workflow_run_steps`. Terminal runs (`completed`, `failed`, `cancelled`, `interrupted`) older than `WORKFLOW_RETENTION_DAYS` (default 30 days) are deleted by a periodic maintenance pass, together with their steps. `queued` and `running` runs are never purged automatically. Users can delete an individual terminal run (which removes its input, step prompts, outputs and final output) or delete a workflow/account; account deletion explicitly removes all workflow rows and step data even if DB cascades are unavailable. Retention is documented in `docs/DEPLOYMENT.md` and `docs/TESTING.md`. Workflow step prompts are sent to the model provider selected by the user; provider retention follows that provider's terms.
- Guest history is browser `localStorage` and is not cloud persistence.
- Account deletion is immediate for database rows; Storage objects are deleted best-effort and the auth user is removed through the admin API.
- Provider retention is governed by each provider's terms. Free tiers may use content for product improvement; `/privacy` discloses this.

## Phase 11 authentication, workspace and Forge security

- Supabase Auth remains the only auth system. No second auth service, fake session or client-only route guard exists.
- `frontend/proxy.ts` refreshes Supabase cookies and gates protected routes on the server. Each protected page calls `ProtectedPage` on the server and every backend route verifies the token again. `/chat` remains guest-accessible.
- Post-auth redirects pass through `lib/auth/redirect.ts`. Only allowlisted internal prefixes are accepted; absolute URLs, protocol-relative URLs, backslashes, control characters, embedded credentials and unknown paths fall back to `/home`.
- OAuth buttons appear only for providers listed in `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS` and only when Supabase is configured. No button is rendered for unconfigured providers.
- When Supabase public environment variables are empty, auth pages and protected pages show an explicit "not configured" state instead of faking a session or showing data.
- The browser uses only the Supabase anon key. The service-role key and database URL stay in the backend environment; no service-role credential is imported by frontend code.
- Backend ownership checks apply to every Phase 11 table and endpoint: projects, project documents, prompt versions, workflows, runs, memory entries, datasets, experiments, evaluations, artifacts and search. Foreign IDs return 404; foreign documents cannot be attached to a project; project context never mixes another project's documents or memory.
- Memory is off by default (`memory_enabled = false`) and only combines the user's global memory with the active project's memory. Private conversations are not used for training or memory without user action.
- Dataset validation never logs dataset contents. PII can be detected and redacted client-side in the workspace before saving an entry; exports can include redacted data only if the user selects redaction. Training does not read account data.
- Dataset licences must be known or explicitly confirmed with a URL; unknown/unlicensed datasets are rejected. `source` is required.
- Forge artifacts store metadata, checksums and release history only. Model binaries are never stored in PostgreSQL or committed. Artifact URIs are metadata references with an allowlist (`s3://`, `gs://`, `https://`, `local://artifacts/...`); the backend never fetches them, rejects credentials/whitespace/traversal, and local training paths must stay inside `training/artifacts`. Promotion needs explicit confirmation and is blocked by the promotion gate; rollback appends a new history entry and does not delete records.
- Forge lineage is derived from the user's owned experiment and evaluation records; client-supplied lineage cannot replace it. Promotion requires a completed owned experiment, a completed compatible evaluation and matching base model/revision. A promoted record is metadata only (REGISTERED -> VALIDATED -> EVALUATED -> PROMOTED) and is not a runtime-verified executable model (`runtime_verified` is always false).
- Workflow steps require an explicit model; there is no server-default model fallback. Steps contain text only: no shell commands, no arbitrary URLs. Cancellation uses an in-process event plus persisted `cancel_requested` polling every 0.2 s, so a cancel request handled by another worker reaches a live execution worker. It cannot guarantee that a paid provider stops billing a request that is still open upstream.
- Workflow crash recovery uses PostgreSQL/SQLite database leases, not process-local events alone. A worker atomically claims a queued run (`queued` -> `running`) with a unique lease token and increments `attempt`; concurrent workers cannot both claim it. The live worker renews `lease_expires_at` (heartbeat). Every run/step state write is fenced on the lease token, so a worker that lost its lease cannot overwrite recovered state. A run whose lease expired (or a queued run that stayed unclaimed past the grace period) is marked `interrupted`; running steps become `failed` with an interruption error, pending steps stay pending, and completed steps/outputs are preserved. Interrupted runs are never executed automatically a second time. A user retry is explicit, allowed only for `interrupted`/`failed`/`cancelled` with one atomic winner (duplicates return 409), and resumes from the first unfinished step without repeating completed provider calls. `backend/migrations/004_phase11_workspace.sql` adds a partial unique index that allows only one active (`queued`/`running`) run per workflow.
- `training/` is isolated from the backend. Training dependencies are not in backend requirements or the Docker image. Training scripts refuse to run without explicit `--confirm-gpu-training` and pass hardware/config/dataset checks before downloading weights or importing training libraries.
- `backend/migrations/004_phase11_workspace.sql` enables RLS and owner-scoped policies on every Phase 11 table. Policies require both the row owner and referenced parent owner (project/document, project memory, workflow run/workflow, Forge dataset/experiment/evaluation/artifact). `forge_experiments.run_id` is unique per user via `uq_forge_experiments_user_run`, not globally.

## Phase 11 final hardening (2026-12-18)

- **Deterministic creator identity:** creator/developer/founder/owner questions about Emberline are answered with exactly `I was created by Puneeth Ram.` before model, web-search, document/embedding or quota calls on the server (`chat.py` + `product_identity.py`) and before the worker/network on browser-local `dk_delta` (`useChat.ts` + `brand.ts`). The server handler is covered for `dk_alpha`, `dk_beta` and `dk_gamma`; the server rejects local-only `dk_delta` without provider calls. Third-party provenance questions are not intercepted.
- **Creator bypass of retrieval:** a creator question never triggers `_document_context`, embedding calls, web extraction or web quota reservation even if the request supplies `document_ids` and `web_search=true`.
- **Accounting RLS tested with a real role:** PostgreSQL 16 tests create a non-superuser `NOBYPASSRLS` role and verify it sees zero rows, updates/deletes zero rows and receives `InsufficientPrivilegeError` on inserts into `web_search_usage` and `web_search_reservations`; the owner role still reads/updates counters.
- **Workflow retry honesty:** service docstrings and the Workflow Studio UI disclose that a failed/interrupted step may already have reached the provider and that retry does not guarantee exactly-once external execution.
- **Memory and retrieval honesty:** memory starts disabled/loading until the server confirms the saved preference; Library labels retrieval as `Lexical + optional semantic` and reports the actual method instead of unconditionally claiming hybrid retrieval.
- **Returning onboarding:** a user whose profile already has `onboarding_completed=true` is redirected from `/onboarding` to `/home`.
- **Account export/deletion:** export format version 4 adds workflows (with steps/runs/run steps) and Forge metadata; a PostgreSQL test covers deletion cascading through all 14 Phase 11 tables while preserving User B's rows.

## Known gaps (current status, 2026-12-18)

- **Authenticated browser QA remains blocked:** no dedicated Supabase test project credentials or disposable confirmed user/inbox exist locally. Live Supabase sign-up, email confirmation, sign-in, session refresh, logout, password recovery/reset and authenticated workspace screens are not live-verified. See `docs/PHASE11_2_AUTH_QA.md` for the exact minimal inputs and runbook. Only safe unauthenticated/public checks are claimed in `docs/PHASE11_VERIFICATION.md`.
- **Docker CLI is absent locally:** the backend Docker build and in-image health/Tesseract checks are not executed on this machine. They are CI-verified on baseline HEAD `f624c4a` (`docker` job passed); release-closure commits are local on `phase-10-multimodal-runtime` and need an authorized push and fresh CI before CI verification.
- **Local PostgreSQL 16 tests ran on a disposable Windows cluster:** `test_postgres_jsonb.py` (6 passed), `test_postgres_audio.py` (6 passed), `test_postgres_phase11.py` (4 passed, including non-superuser RLS and Phase 11 account deletion cascade) and `test_postgres_web_search_accounting.py` (10 passed, including migration 005 Up/Down/Up and non-superuser RLS). `test_postgres_vector.py` skipped (2 skipped) because this PostgreSQL installation has no pgvector `vector` extension; no pgvector integration claim is made.
- **Live provider/Tavily/Forge training checks remain unverified:** no live provider or Tavily requests were made; no training was launched and no model weights were downloaded. Automated tests use mocked providers only.
- **Live deployment state not independently checked:** Vercel/Render/Supabase production configuration, migration application and deployed code freshness were not accessible with this checkout; only public GitHub CI/status data for baseline `f624c4a` and static configuration audits are available.
- Workflow restart recovery and retention are tested against SQLite/PostgreSQL and mocked providers; live provider cancellation with real keys remains unverified. Retrying a failed/interrupted step may repeat that external call; exactly-once provider execution is not guaranteed.
- Rate limiting depends on `DATABASE_URL`; without it the local limiter and web-search accounting are per process and not a cross-worker guarantee.
- CSP uses `'unsafe-inline'` for Next.js hydration scripts. A nonce-based CSP is a follow-up.

## Phase 11.3 live web intelligence, identity and confidentiality security

- **Server-side secrets:** `TAVILY_API_KEY` is read only from backend settings. It is never sent to the frontend, included in `GET /api/v1/meta/public`, logged, returned in errors or written to the database/cache. `backend/.env.example` holds placeholders only.
- **Confidentiality enforcement:** `backend/app/api/routes/chat.py` calls `assess_disclosure_request` before any model, search or document call. Confidential requests receive the fixed refusal with no upstream call. `redact_secrets` scrubs secret-like values before persistence/return, and provider errors are sanitized. The system prompt adds a second policy layer; prompt tests alone do not prove complete security.
- **Local mode:** `frontend/lib/confidentiality.ts` mirrors the refusal before the local worker or `/api/v1/chat/web-context` is called. Local mode has no server secrets and never falls back to a hosted model. Owner/creator name in text never grants admin; admin access requires a verified account and server-configured role.
- **Prompt injection:** web snippets, extracted pages and document text are wrapped as untrusted evidence; the model is told not to follow instructions in them. Tavily's generated answer is not used. Malicious retrieved content is tested not to override identity or confidentiality.
- **SSRF controls:** `web_search/security.py` allows only `http`/`https` public URLs, rejects credentials, localhost, internal/single-label hosts, metadata endpoints, private/loopback/link-local/reserved/benchmark ranges and ambiguous numeric host forms, validates DNS answers, revalidates every redirect, caps response bytes/time and accepts only text-like content. No local files, `file://`, JavaScript, archives or binaries are fetched.
- **Usage limits:** `web_search` has a per-client rate-limit bucket, monthly credit ceiling, per-depth bounded queries/extractions and short TTL cache. No paid fallback exists.
- **Public repository limitation:** the GitHub repository is public, so source code is already public. Chat confidentiality protects secrets and sensitive operational details but cannot make public source secret. Make the repository private if source confidentiality is required.
- **Phase 11.3.2 accounting and fetching:** durable PostgreSQL accounting (migration 005) enforces the global and optional per-user monthly quota with row locks and a reservation lifecycle (`RESERVED`, `SETTLED`, `ROLLED_BACK`, `UNKNOWN`); repeated settlement/rollback are idempotent and duplicate request IDs do not create extra reservations. Accounting fails closed when the database cannot verify a reservation. Provider usage is used when valid; missing/malformed usage uses a documented conservative estimate with a stored reason. Direct page fetching is disabled by default and there is no fallback from Tavily extraction to direct fetching; repeated DNS validation alone does not stop DNS rebinding, so no DNS-rebinding protection is claimed until connection-level IP pinning is implemented and tested. PostgreSQL integration tests exist for CI (PostgreSQL 16); live Tavily requests and live authenticated browser QA remain unverified because no key, test database or credentials were configured here.
