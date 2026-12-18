# EMBERLINE — PHASE 11.3.2
# DATABASE ATOMICITY, RESERVATION RECOVERY AND SECURITY VERIFICATION

**Date:** December 18, 2026  
**Branch:** phase-10-multimodal-runtime  
**Status:** IMPLEMENTED AND TESTED LOCALLY; POSTGRESQL SUITE AND LIVE PROVIDER VERIFICATION NOT RUN LOCALLY

Phase 11.3.2 continues Phase 11.3.1. All earlier Phase 1–11.3.1 changes are preserved. No commit, push, merge or deploy was done. No paid provider was configured. No real Tavily request was made. No production data was changed.

---

## 1. PostgreSQL quota atomicity

### Schema fix

The earlier proposed expression primary key `PRIMARY KEY (provider, billing_period, COALESCE(user_id, 'global'))` was invalid for PostgreSQL. It was replaced in `backend/migrations/005_web_search_accounting.sql` with a stored generated column:

```sql
user_key TEXT GENERATED ALWAYS AS (COALESCE(user_id, '__global__')) STORED NOT NULL
PRIMARY KEY (provider, billing_period, user_key)
```

The reservation table uses the same generated `user_key` column.

### Atomic reservation (`DbWebSearchUsage`)

- Runs inside one database transaction (`backend/app/services/web_search/usage.py`).
- Locks the global counter row with `SELECT ... FOR UPDATE` before checking `monthly_credit_limit`.
- Locks the per-user counter row in the same transaction when `user_monthly_credit_limit > 0`; the user quota is checked independently.
- Lock order is always global then user to avoid deadlocks.
- Duplicate `request_id` returns the existing reservation (`status="duplicate"`) and never inserts a second row or adds credits. A race on the unique `request_id` constraint is handled by returning the existing row.
- Returns an explicit `ReservationResult` (`granted`, `status`, `reservation_id`, `request_id`, `estimated_credits`, `actual_credits`, `reason`, `existing_status`, `idempotent`).
- Any database error returns `status="unavailable"` (`granted=False`). `record_reservation` raises `AppError("web_search_unavailable", ..., 503)` and the service does not call the provider (fail closed).
- Limits: global `WEB_SEARCH_MONTHLY_CREDIT_LIMIT`; optional per-user `WEB_SEARCH_USER_MONTHLY_CREDIT_LIMIT` (0 = disabled).

Concurrency claims are based on PostgreSQL row locks and CI integration tests, not asyncio-only tests.

## 2. Durable reservation lifecycle

Table `web_search_reservations` tracks:

- `reservation_id` (primary key)
- `request_id` (unique)
- `provider`
- `billing_period`
- `user_id` and generated `user_key`
- `estimated_credits`, `actual_credits`
- `status` (`RESERVED`, `SETTLED`, `ROLLED_BACK`, `UNKNOWN`)
- `estimate_reason`, `reconciliation_reason`
- `created_at`, `updated_at`, `settled_at`, `rolled_back_at`

Behavior:

- **Settlement is idempotent.** Repeated settlement returns the existing settled state with `idempotent=True`; credits are not added twice. Settlement after rollback is rejected with `status="conflict"` and no counter change.
- **Rollback is idempotent.** Repeated rollback returns `rolled_back` with `idempotent=True`; credits are not subtracted twice. Rollback after settlement is rejected with no counter change.
- **Crashes and abandoned reservations.** `abandoned_reservations(older_than_seconds)` lists stale `RESERVED`/`UNKNOWN` rows without releasing credits. `mark_abandoned_unknown(...)` moves stale `RESERVED` rows to `UNKNOWN` while keeping credits held. Reservations are never auto-released because of age.
- **Conservative reconciliation.** `rollback()` keeps `UNKNOWN` rows held (`status="kept_unknown"`). `reconcile_unknown()` charges at least the held estimate by default; credits are released only when the caller sets `provider_confirmed_no_charge=True`.
- Process-local `WebSearchUsage` mirrors idempotent settlement/rollback, duplicate request IDs and conservative UNKNOWN reconciliation.

## 3. Actual provider usage

`TavilyProvider` now returns `credits_source` and `estimate_reason` on search and extract responses.

- Valid provider-reported `usage.credits` is used directly (`credits_source="provider"`).
- Missing usage records the documented conservative estimate with `estimate_reason="provider_usage_missing"`.
- Malformed values (non-numeric, boolean, fractional, negative) use the estimate with `provider_usage_malformed`.
- Zero uses the estimate with `provider_usage_nonpositive`.
- The reason is stored on the reservation (`estimate_reason` column; process-local `ReservationRecord.estimate_reason`).
- The service now reserves before each provider call, settles with actual or estimated credits and the reason, and rolls back when the provider call raises or is cancelled. It no longer silently calls `usage.record()` after provider success.

Documented conservative estimates: search 1 credit (basic) or 2 (advanced); extraction 1 credit per 5 URLs (basic) or 2 per 5 (advanced).

## 4. Safe fetching

- `DIRECT_FETCH_DISABLED = True` in `security.py`; `SafeFetcher` is disabled by default and raises `AppError("web_search_direct_fetch_disabled", ..., 503)` before any network call unless a caller explicitly passes `allow_direct_fetch=True`.
- The research service has no fallback from Tavily extraction to direct fetching. Tavily extraction stays available. When extraction fails or returns no content, the service uses public search snippets with a labelled warning.
- Docstrings and docs now state that repeated DNS validation is a check, not connection pinning, and do not claim DNS-rebinding protection without connection-level IP pinning.
- No connection-level DNS pinning was implemented in this phase. Direct fetching remains off by default.
- URL syntax, private/loopback/link-local/metadata/ambiguous numeric address rejection, redirect re-validation, timeout/byte/content-type limits remain in place for callers that explicitly enable the guarded fetcher.

## 5. PostgreSQL integration tests

New file `backend/tests/test_postgres_web_search_accounting.py` (8 tests), using disposable PostgreSQL with localhost/prod guards, covering:

- Migration 005 Up, generated column and conventional primary key, idempotent re-apply, Down and Up recovery.
- Concurrent global reservations across two independent workers/engines.
- Two workers cannot jointly exceed the configured global quota.
- Concurrent per-user reservations and independent per-user quota.
- Duplicate request IDs create one reservation and one counter update.
- Settlement idempotency; rollback idempotency; conflicts after opposite terminal state.
- Crash-like abandoned reservations: no auto release, UNKNOWN transition, conservative reconciliation, confirmed no-charge release.
- Database-unavailable fail-closed behavior for `DbWebSearchUsage` and for `WebResearchService` (provider not called).

CI: `.github/workflows/ci.yml` now has a `postgres-web-search-accounting` job using `postgres:16` and runs this test file.

**Local result:** the PostgreSQL suite was **skipped** because no `TEST_DATABASE_URL` is configured and no local PostgreSQL/Docker is available. The suite has not been executed locally.

## 6. Confidentiality regression

Added `backend/tests/test_phase11_3_2_confidentiality_regression.py`:

- Creator questions return exactly `"I was created by Puneeth Ram."`.
- Public product information and general architecture explanations remain allowed.
- Normal programming questions are not blocked (Python, JavaScript, SQL, React, git, HTTP, FastAPI, lists/tuples, general summaries, weather, web search requests).
- Internal source, schema, prompts, environment variables and API keys remain refused; configured secrets are redacted.
- Claiming to be Puneeth Ram or the owner never grants admin; authorization refusal requires a verified account identity.
- Upstream provenance remains truthful and allowed: Google for Gemini, OpenAI for GPT-OSS, Alibaba's Qwen team for Qwen.
- Creator questions no longer consume the `web_search` rate-limit bucket, and an autouse test fixture clears the process-local rate limiter between tests to remove an order-dependent flaky failure.

No broad keyword filter was added.

## 7. Full regression results

### Backend

Command: `cd backend && ALLOW_GUEST=true PYTHONPATH=. python -m pytest -o addopts="" -q`

Result: **680 passed, 27 skipped, 1 warning** (warning is the pre-existing PyMuPDF `fitz` deprecation warning).

New tests in this phase:

- `test_phase11_3_2_accounting.py` — actual provider usage/estimate reasons, idempotency, safe fallback, direct-fetch default disabled.
- `test_phase11_3_2_confidentiality_regression.py` — confidentiality regression.
- `test_postgres_web_search_accounting.py` — 8 tests (skipped locally).
- Updated `test_phase11_3_web.py` — direct fetch disabled by default plus guarded fetcher cases with explicit `allow_direct_fetch=True`.

### Frontend

- Lint: **pass** — 0 errors, 8 pre-existing unused-variable warnings in `tests/phase11_3.test.tsx`.
- Typecheck: **pass**.
- Tests: **190 passed, 0 failed** (16 test files).
- Production build: **success** (Next.js 16.5.1).
- No frontend code was changed in this phase. UI was not visually reviewed in a browser.

### PostgreSQL integration

- Local: **not run** (27 skipped includes the 8 new PostgreSQL web-search tests; no database configured).
- CI: job added for PostgreSQL 16. It has not run yet.

## 8. Implemented vs tested vs production-verified

| Area | Implemented | Tested locally | Production verified |
| --- | --- | --- | --- |
| Atomic global/per-user quota in PostgreSQL | Yes | CI test written; skipped locally | No |
| Durable reservation lifecycle and idempotency | Yes | CI test written; skipped locally | No |
| Fail-closed accounting | Yes | Unit test with unreachable DB passed | No |
| Provider actual usage and estimate reasons | Yes | Mocked provider tests passed | No (no real Tavily key/request) |
| Direct fetch disabled by default | Yes | Focused tests passed | No |
| DNS-rebinding protection | No (direct fetch disabled; no pinning claimed) | Syntax/guard tests passed | No |
| Confidentiality and identity regression | Yes | 18+ focused tests passed | Not applicable |
| Frontend regression | Existing work preserved | 190 tests, lint, typecheck, build passed | No visual/browser QA |
| Live Tavily search | Existing integration preserved | Not run | No |
| Authenticated browser QA | Not run | Not run | No |

## 9. Remaining limitations and risks

1. The new PostgreSQL integration tests have not run in this environment. They must run in CI on PostgreSQL 16 before the database path is treated as verified.
2. Live Tavily requests remain unverified because no key is configured and real requests are forbidden here.
3. Direct page fetching remains disabled. DNS-rebinding protection for direct fetching is not implemented; only provider extraction is used by default.
4. The search/extraction result cache remains process-local (keyed by provider, mode, user scope and query parameters). Durable accounting is shared when `DATABASE_URL` is configured.
5. Without `DATABASE_URL`, usage remains process-local and is not a cross-worker billing guarantee.
6. Authenticated browser QA and visual UI review were not performed.
7. No backend linter is configured in the project; frontend lint was run.

## 10. Changes to files

- `backend/migrations/005_web_search_accounting.sql` (new)
- `backend/app/services/web_search/usage.py`
- `backend/app/services/web_search/service.py`
- `backend/app/services/web_search/tavily.py`
- `backend/app/services/web_search/types.py`
- `backend/app/services/web_search/security.py`
- `backend/app/api/routes/chat.py` (identity questions do not consume web-search rate bucket)
- `backend/app/core/config.py` (`web_search_user_monthly_credit_limit`)
- `backend/.env.example`
- `backend/tests/conftest.py` (rate limiter reset between tests)
- `backend/tests/test_phase11_3_web.py`
- `backend/tests/test_phase11_3_2_accounting.py` (new)
- `backend/tests/test_phase11_3_2_confidentiality_regression.py` (new)
- `backend/tests/test_postgres_web_search_accounting.py` (new)
- `.github/workflows/ci.yml` (PostgreSQL 16 job)
- `docs/WEB_INTELLIGENCE.md`, `docs/SECURITY.md`, `docs/DEPLOYMENT.md`, `docs/ARCHITECTURE.md`
- `EMBERLINE_PHASE_11_3_1_REPORT.md` and prior uncommitted Phase 11.3.1/11.3.2 identity work preserved.

## 11. Final status

**READY FOR CI VERIFICATION.**

Implemented and locally tested: atomic database code, reservation lifecycle, fail-closed behavior, actual-usage handling, direct-fetch disablement, confidentiality regression, backend 680 passed, frontend 190 passed with lint/typecheck/build success.

Not verified locally: PostgreSQL 16 integration suite (skipped, CI job added) and live Tavily search (no key, real requests forbidden).
