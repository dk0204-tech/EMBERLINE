# Emberline Phase 3.1 — Final Model Engine Hardening

Date: 2026-12-14
Base: `1773f8c` ("Stabilize model discovery and provider reliability")
Working tree: uncommitted Phase 3.1 corrections on top of Phase 3
No commit, push, deploy, migration, paid request or provider-default change was made.

Phase 3 was committed before this phase started. The Phase 3.1 edits are the
only changes described here.

---

## 1. Forced catalogue refresh protection

### Existing authorization mechanism

There is no operator or admin role in the application. Authentication is
Supabase user sign-in (`user_optional` / `user_required`); no role claim or
service token is checked anywhere. Because no existing mechanism can identify
an operator, the requested fallback applies: strict rate limiting plus
single-flight and cooldown.

### What changed

Both endpoints now resolve an optional identity and apply a dedicated
`refresh` rate limit:

- `GET /api/v1/models?refresh=true`
- `GET /api/v1/health/providers?refresh=true`

Ordinary listing (`refresh` absent or `false`) is still public, cached and
non-blocking. The rate limiter is only touched when refresh is requested.
Identity is best-effort (`user_if_present`): a missing, expired or malformed
token is treated as anonymous, so public listing works even with guest mode
disabled. A valid token is used only for rate-limit bucketing.

| Protection | Behaviour |
|---|---|
| Strict limit | `refresh_rate_limit_per_minute` (default 2) per user id, or per hashed client IP for guests. It is always the minimum of the normal allowance and this limit. |
| No operator role | A present bearer token is validated for identity. When the app has no auth configured, guest mode is unchanged. |
| Single-flight | A forced Hugging Face refresh takes `_forced_refresh_lock`. A second concurrent forced refresh gets `409 refresh_in_progress` and performs no outbound call. |
| Cooldown | `refresh_min_interval_seconds` (default 30) blocks a second forced Hugging Face discovery with `429 refresh_too_soon`. No outbound request is made. |
| Health refresh lock | A concurrent forced health pass gets `409 refresh_in_progress`. |
| Background refresh | Still one task, still single-flight, still returns the cache immediately. |
| Secrets | Responses contain only stable codes (`last_error`, discovery `errors`) and never the Hugging Face token or upstream error text. Failure logs record the exception class only, not its message. |

Rate limiting uses the existing limiter: shared PostgreSQL counters when a
database is configured, otherwise the process-local sliding window. This is
the same behaviour as chat, OCR and image limits.

Files: `backend/app/api/routes/meta.py`, `backend/app/core/rate_limit.py`,
`backend/app/core/config.py`, `backend/app/providers/router.py`,
`backend/app/auth/deps.py`.

---

## 2. Execution-status semantics

`execution_status` now has three values:

| Value | Meaning |
|---|---|
| `available` | The model id was verified through provider metadata (or the Hugging Face mapping was validated) and the provider is not known to be down. |
| `configured_unverified` | The provider is configured but the specific model has not been verified. It is still listed and selectable. |
| `unavailable` | The provider is known to be down, or a successful metadata check did not list the model. |

A configured model is never reported `available` only because its API key
exists. `unavailable_reason` is `provider_unavailable`, `model_id_missing`, or
`null`.

`resolve_info()` does not check `execution_status`. Selection and chat still
work for `configured_unverified` models, as before.

---

## 3. Verification levels

Each model now separates four levels:

| Field | Meaning |
|---|---|
| `connectivity_verified` | `true` / `false` / `null`. Provider health and authentication answered. |
| `model_id_verified` | The provider metadata list contains the configured remote id. Always `false` for Hugging Face. |
| `hosted_mapping_validated` | Hugging Face only: the Hub inference-provider mapping was validated. `null` for other providers. |
| `inference_verified` | Always `false`. No generation request is made for verification. |

`verification_level` summarises the highest level reached:
`none`, `connectivity`, `model_id`, `hosted_mapping` or (in future, explicit
opt-in only) `inference`.

Existing fields are kept:

- `provider_available` — provider connectivity.
- `verification_status` — `verified`, `unverified` or `unavailable`.
- `model_verified` — `true` only for metadata-verified models.

Rules preserved and strengthened:

- A failed metadata request stores `unverified`, never `unavailable`. A model is not called missing because the check could not run.
- A successful metadata request that omits the id stores `unavailable`.
- Metadata verification does not prove inference. `inference_verified` stays false, and provider health responses also carry `inference_verified: false`.
- No automatic inference verification exists. It would need a separate explicit operator approval, which this phase did not add.

---

## 4. Tests added

`backend/tests/test_phase3_1_hardening.py` (13 tests):

1. Unauthenticated forced model refresh returns `200` once, then `429 rate_limited`.
2. Public model listing still returns `200` with guest mode disabled.
3. An expired token does not break public model listing.
4. Forced provider-health refresh is rate limited the same way.
5. Two concurrent forced refreshes: the second gets `409 refresh_in_progress`.
6. A second forced refresh inside the cooldown gets `429 refresh_too_soon` and makes no outbound call.
7. A failed forced refresh after an outage returns `200`, `last_error: hf_discovery_failed`, and neither the response nor the log contains the token or upstream error text.
8. Configured but unverified model: `configured_unverified`, not selectable-blocked.
9. Model id verified through metadata: `available`, `model_id_verified: true`, `inference_verified: false`.
10. Provider unavailable leaves verification `unverified` with reason `provider_unavailable`.
11. Missing model id gives reason `model_id_missing`.
12. Hugging Face shows `hosted_mapping`, not `model_id`.
13. Provider health never claims inference verification.

Two Phase 3 expectations were updated to the corrected semantics:
`configured_unverified` instead of `available` for unchecked models.

---

## 5. Exact commands and results

Backend:

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -o addopts="" -q
```

Result: **194 passed, 1 skipped, 0 failed** in 11.2 s.
Skipped: `tests/test_ocr.py:79` (Tesseract binary not installed).
Warning: one pre-existing `fitz` FutureWarning.

Focused suite:

```bash
./.venv/Scripts/python.exe -m pytest -o addopts="" -q tests/test_phase3_1_hardening.py
# 13 passed
```

Frontend (no frontend source changed in this phase):

```bash
cd frontend
npm test
npm run lint
npm run typecheck
npm run build
```

Result:

- `npm test`: **42 passed** in 4 files.
- `npm run lint`: exit 0.
- `npm run typecheck`: exit 0.
- `npm run build`: exit 0, Next.js 16.5.1, 8 static routes.
- `npm ci` was run and passed in Phase 3 on the same dependency set; no dependency or lockfile changed in Phase 3.1.

No provider was contacted. Every provider test uses mocked HTTP. No paid
inference was made.

---

## 6. Environment and deployment changes

Two optional settings were added with safe defaults:

| Setting | Default | Purpose |
|---|---|---|
| `REFRESH_RATE_LIMIT_PER_MINUTE` | `2` | Strict per-identity limit for forced refresh requests. |
| `REFRESH_MIN_INTERVAL_SECONDS` | `30` | Cooldown between forced Hugging Face discoveries. |

No existing environment variable changed. No migration was added. API changes
are additive: `execution_status` can now be `configured_unverified`, and the
new verification fields appear on model and health payloads.

Operational note: if an operator triggers a forced refresh, a repeated request
inside 30 seconds returns `429 refresh_too_soon`, and a third request inside a
minute returns `429 rate_limited`.

---

## 7. Remaining limitations

1. **No true operator identity.** Forced refresh is public but strictly rate limited and single-flight. A dedicated operator token or role is still recommended.
2. **Guest limit is per IP.** Behind a shared proxy or NAT, many clients can share one bucket. This is existing limiter behaviour.
3. **Shared rate limit needs a database.** Without one, limits are per process, as before.
4. **Cooldown covers Hugging Face discovery only.** Forced provider-health passes are rate limited and locked, but have no cooldown.
5. **`available` means metadata-verified, not inference-verified.** Inference verification is not implemented; it requires explicit operator approval and an actual paid call.
6. **Hugging Face can stay `verified` from the last good check during an outage.** The catalogue deliberately keeps the previous mapping, so `last_checked` and `last_error` must be read together.
7. **No UI change.** The metadata is available, but the interface does not add a new badge for `configured_unverified`. The design was not changed, as required.
8. **No live check.** No credentials were used and no provider was contacted.
9. **Phase 3 limitations still apply:** Hugging Face vision metadata gap, no backend dependency lock, no browser-local revision pin.
