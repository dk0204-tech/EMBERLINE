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
- RLS policies in `supabase/migrations/0001_init.sql` and `0002_phase2.sql` protect direct database and Storage access.
- Account deletion removes the profile (cascading conversations, messages, documents, chunks, images, preferences, usage), attempts to delete each stored image, then calls the Supabase admin API to delete the auth user when the service role is configured.
- Account export returns only rows owned by the caller.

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
- Workflow inputs and step outputs remain in `workflow_runs` / `workflow_run_steps` until the user deletes the workflow, deletes the account, or the database is purged. There is no automatic TTL purge. Workflow step prompts are sent to the model provider selected by the user; provider retention follows that provider's terms.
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
- Workflow steps require an explicit model; there is no server-default model fallback. Steps contain text only: no shell commands, no arbitrary URLs. Cancellation uses an in-process event plus persisted `cancel_requested` polling every 0.2 s, so a cancel request handled by another worker reaches a live execution worker. It does not resume or clean up a run after a server restart or Render spin-down, and it cannot guarantee that a paid provider stops billing a request that is still open upstream.
- `training/` is isolated from the backend. Training dependencies are not in backend requirements or the Docker image. Training scripts refuse to run without explicit `--confirm-gpu-training` and pass hardware/config/dataset checks before downloading weights or importing training libraries.
- `backend/migrations/004_phase11_workspace.sql` enables RLS and owner-scoped policies on every Phase 11 table. Policies require both the row owner and referenced parent owner (project/document, project memory, workflow run/workflow, Forge dataset/experiment/evaluation/artifact). `forge_experiments.run_id` is unique per user via `uq_forge_experiments_user_run`, not globally.

## Known gaps (Phase 11.1 audit status)

- Local PostgreSQL and Docker were unavailable. `backend/tests/test_postgres_phase11.py` was added and runs in the dedicated `postgres-phase11` CI job (PostgreSQL 16, non-superuser `rls_tester` role). It is skipped until CI or a disposable local database runs it; SQLite/static checks do not prove PostgreSQL RLS.
- Live Supabase sign-in, email confirmation, password reset, OAuth callback and session refresh were not verified because Supabase public credentials were empty locally. Mock tests and local browser checks of the unconfigured and demo-configured forms do not prove live Supabase authentication.
- Real-browser visual QA in Chrome 159 covered auth forms (sign-in, sign-up, forgot/reset/verify states), unconfigured protected-page states and guest chat at desktop and true mobile widths. Authenticated workspace screens (onboarding, dashboard, projects, prompt studio, workflow studio, memory, library, Forge) and their modals were not viewed because no real session existed.
- Workflow restart/spin-down recovery is not implemented: a run interrupted by process death remains queued/running in the database. Live provider cancellation was not tested with real provider keys.
- Live provider cancellation is verified only against the mocked transport and direct database tests; a real upstream cancellation test needs provider keys.
- Rate limiting depends on `DATABASE_URL`; without it the local limiter is per process.
- CSP uses `'unsafe-inline'` for Next.js hydration scripts. A nonce-based CSP is a follow-up.
