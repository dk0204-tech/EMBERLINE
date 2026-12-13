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
- Guest history is browser `localStorage` and is not cloud persistence.
- Account deletion is immediate for database rows; Storage objects are deleted best-effort and the auth user is removed through the admin API.
- Provider retention is governed by each provider's terms. Free tiers may use content for product improvement; `/privacy` discloses this.

## Known gaps

- RLS and two-user isolation require a real Supabase project and two real accounts. Mocked token tests do not prove RLS.
- Live provider cancellation is verified only against the mocked transport; a real upstream cancellation test needs provider keys.
- Rate limiting depends on `DATABASE_URL`; without it the local limiter is per process.
- CSP uses `'unsafe-inline'` for Next.js hydration scripts. A nonce-based CSP is a follow-up.
