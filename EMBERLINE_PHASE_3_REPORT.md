# Emberline Phase 3 — Model Engine Stabilisation and Reliability

Date: 2026-12-14
Branch: `main` at `d1b4a7b` (no commit and no push were made)
Scope: reliability, correctness and reproducibility of the existing model engine.

No live provider call was made. All provider tests use mocked HTTP. No paid
inference was run. No application UI was redesigned. No database migration was
changed.

---

## 1. Original findings and whether they still existed

The findings below come from `EMBERLINE_MODEL_AUDIT.md`. Each one was checked
against the code at `d1b4a7b` before any change.

| # | Original finding | Still existed? | Result |
|---|---|---|---|
| 1 | `frontend/package.json` and `frontend/package-lock.json` do not match | **No, not in this tree** | The lockfile root entry and every direct dependency match `package.json` exactly. `npm ci` installed 641 packages with 0 vulnerabilities, `npm ls --depth=0` reported no invalid or missing package, and `npm install --package-lock-only` produced no diff. No dependency or lockfile change was needed. |
| 2 | `GET /api/v1/models` can wait up to 25 s for Hugging Face discovery | **Yes** | `meta.py` awaited `ensure_huggingface_catalog()` and the router awaited `discover()` under a 25 s timeout. Fixed in section 4. |
| 3 | One malformed `HF_HOSTED_ALLOWED_MODELS` entry disables the whole hosted catalogue | **Yes** | `parse_allowed_models()` raised on the first bad entry, so no model was registered. Fixed in section 4. |
| 4 | Gemini, Groq and xAI transport failures become `internal_error` | **Yes** | No adapter caught `httpx.TimeoutException` or `httpx.TransportError` around the stream. Those exceptions escaped to the generic chat handler. Fixed in section 5. |
| 5 | `model_verified` is always `false`; configured models look usable without checking | **Yes** | The router hardcoded `model_verified: False` in `available_models()` and `health()`. Fixed in section 6. |
| 6 | Empty-catalogue text mentions only Gemini, Groq and xAI | **Yes** | `ChatWorkspace.tsx` named only three keys. Fixed in section 7. |
| 7 | Local Qwen is missing from the Settings model list | **Yes** | Settings rendered only `api.models()`. Fixed in section 7. |
| 8 | Local provider metadata uses `browser` and `browser-local` | **Yes** | `LOCAL_MODEL_INFO.provider` was `'browser'`; saved messages used `'browser-local'`. Fixed in section 7. |
| 9 | Selecting a conversation does not restore its model | **Yes** | `selectConversation()` restored messages but not `model`. Fixed in section 7. |
| 10 | Hardcoded FLUX labels in the UI | **Yes** | Settings and Image Studio had fixed `FLUX.2 Klein 4B` text. Fixed in section 7. |
| 11 | HF vision detection reads `architecture.input_modalities`, which the Hub often omits | **Yes** | Not changed. It is a Low-severity metadata gap, listed in section 9. |
| 12 | Backend dependencies have no lock file | **Yes** | Not changed. It is outside this phase and listed in section 9. |
| 13 | Browser-local model repo is not pinned to a revision | **Yes** | Not changed. It is listed in section 9. |

The audit's provider inventory was re-checked: Gemini, Groq text, Groq vision,
xAI, Hugging Face hosted inference, browser-local Qwen and Cloudflare image
generation are still the only model paths. Retrieval is still lexical, not an
embedding model.

---

## 2. Files modified

Backend:

- `backend/app/providers/transport.py` **(new)** — shared mapping from transport and HTTP status failures to stable provider errors.
- `backend/app/providers/base.py` — optional `model_ids()` metadata hook.
- `backend/app/providers/gemini.py` — error normalisation, `model_ids()`, client close fix.
- `backend/app/providers/groq.py` — error normalisation, empty response, `model_ids()`.
- `backend/app/providers/xai.py` — error normalisation, empty response, `model_ids()`.
- `backend/app/providers/huggingface.py` — per-entry allowlist parsing, outage-safe catalogue, `last_error`.
- `backend/app/providers/router.py` — background discovery, single-flight, verification cache, availability metadata.
- `backend/app/api/routes/meta.py` — non-blocking model list, optional `?refresh=true`, safe image model metadata.
- `backend/tests/test_huggingface.py` — mixed allowlist, deduplication, cache survival, background refresh, timeout, credential-free startup.
- `backend/tests/test_phase3_reliability.py` **(new)** — per-provider transport/status tests, partial-stream tests, verification tests, non-blocking endpoint test.

Frontend:

- `frontend/lib/local-inference/model-config.ts` — one local provider id, `restoreModelId()` helper.
- `frontend/lib/types.ts` — optional `image_model` and `image_model_label` in `PublicConfig`.
- `frontend/components/chat/ChatWorkspace.tsx` — empty-catalogue text, conversation model restore.
- `frontend/components/settings/SettingsPanel.tsx` — local Qwen in the model list, backend image label.
- `frontend/components/image-studio/ImageStudio.tsx` — backend image label.
- `frontend/tests/local-inference.test.ts` — provider id and model-restore tests.

No application route, database schema, migration, authentication path, storage
path or SSE event format was changed.

---

## 3. Dependency versions before and after

No dependency was added, removed or changed. Before and after are identical.

| Package | package.json range | Lockfile / installed |
|---|---|---|
| next | `^16.5.1` | 16.5.1 |
| react / react-dom | `^19.1.0` | 19.3.1 |
| vitest | `^4.1.12` | 4.1.12 |
| eslint | `^9.39.5` | 9.39.5 |
| eslint-config-next | `^16.5.1` | 16.5.1 |
| @huggingface/transformers | `^4.3.2` | 4.3.2 |
| @supabase/supabase-js | `^2.45.4` | 2.120.0 |
| typescript | `^5.7.2` | 5.9.3 |
| vite | `^6.4.6` | 6.4.6 |

`package-lock.json` was not edited, because it already matched `package.json`.
The direct dependencies imported by the frontend are all declared: `next`,
`react`, `react-dom`, `lucide-react`, `ogl`, `react-markdown`, `remark-gfm`,
`react-syntax-highlighter`, `@supabase/ssr`, `@supabase/supabase-js` and
`@huggingface/transformers` (worker only).

---

## 4. Hugging Face discovery architecture after changes

There is still one catalogue: `HostedModelCatalog`, owned by the single
`HuggingFaceProvider` inside `ModelRouter`. No second registry was added.

### Non-blocking listing

`GET /api/v1/models` now does this:

1. If Hugging Face is not configured, return the catalogue immediately.
2. If the cached catalogue is fresher than `provider_health_ttl_seconds` (300 s by default), return it immediately.
3. If it is stale, start **one** background `asyncio` task and return the cached catalogue immediately.
4. If a refresh is already running, do not start another one.
5. `GET /api/v1/models?refresh=true` and `GET /api/v1/health/providers?refresh=true` are explicit operator requests and wait for discovery. The old `refresh=true` health behaviour is preserved.

Startup still calls `ensure_huggingface_catalog()` and stays fail-soft: with no
credentials it does nothing, and a failed refresh never stops the service from
booting.

`ModelRouter.close()` cancels a running background task during shutdown.

### Discovery metadata

`hosted_discovery` now contains:

- `enabled`
- `models` (public id, provider, provider model id, licence)
- `errors` (per-entry or per-model sanitised codes)
- `last_checked` (last successful check only)
- `stale`
- `refreshing`
- `last_error` (outage code, or `null`)

No token, request URL with query, request body or authorization header is
returned or logged.

### Outage behaviour

`HostedModelCatalog.mark_failure()` records the failure code but keeps the
previous models and their `last_checked` time. Only a genuine metadata answer
(valid models, or models rejected by validation) replaces the catalogue. A Hub
timeout, DNS/connect failure, 401/403, rate limit or 5xx therefore never removes
a previously valid catalogue. The 25 s router timeout is also recorded as
`hf_timeout` without touching the models.

### Per-entry allowlist validation

`parse_allowed_models()` now parses each entry on its own:

- Valid entries are registered.
- Invalid model ids and invalid provider pins are rejected individually.
- Errors are keyed by the entry text, truncated to 120 characters, with a stable code: `hf_invalid_model_id` or `hf_invalid_provider_id`.
- Repeated entries are ignored; the first entry for a model wins, so an explicit `model@provider` pin is preserved.
- Existing task, gated-model, licence, live-provider and provider-pin validation is unchanged.
- A model whose provider mapping is invalid is still not registered.
- If every entry is invalid, the catalogue is empty and each error is reported.

---

## 5. Provider error handling changes

New module `backend/app/providers/transport.py` gives Gemini, Groq and xAI one
vocabulary:

| Condition | Code | HTTP status |
|---|---|---|
| `httpx.TimeoutException` (before text) | `provider_timeout` | 504 |
| `httpx.ConnectError` / `httpx.NetworkError` / other `httpx.TransportError` (before text) | `provider_unavailable` | 503 |
| Upstream interruption after text | `provider_unavailable` | 502 |
| 401 / 403 | `provider_auth_failed` | 502 |
| 404 | `model_not_available` | 400 |
| 429 | `provider_rate_limited` | 429 |
| 5xx | `provider_unavailable` | 503 |
| Other 4xx | `provider_error` | 502 |
| 200 with no text | `empty_response` | 502 |

Each adapter:

- wraps the upstream stream in `try/except` for timeout and transport failures;
- tracks whether text was already emitted, so a partial answer gets a clear interruption message;
- reads and closes the response with the existing async context manager;
- maps status codes before reading the body;
- logs only provider name and status — never a token, header or body;
- keeps the existing SSE deltas, `done`, `warning` and `provider` events;
- never switches provider silently (the existing opt-in fallback path is unchanged).

Groq and xAI now also raise `empty_response` instead of yielding nothing.
Gemini keeps its `content_filtered` mapping. The Hugging Face adapter keeps its
existing richer codes (`hf_timeout`, `hf_stream_interrupted`,
`hf_insufficient_credits`, `hf_model_gated`, `hf_invalid_request`,
`model_not_supported`) so frontend behaviour does not change.

---

## 6. Model verification state design

`available_models()` now returns five separate concepts per model:

| Field | Meaning |
|---|---|
| `configured` | Provider credentials and configuration are present. Still always `true` for listed models. |
| `provider_available` | Last recorded/recent provider health: `true`, `false`, or `null` when unknown. |
| `model_verified` | The specific upstream model id was found by a non-generation metadata check (or, for HF, the validated Hub mapping). |
| `verification_status` | `verified`, `unverified` or `unavailable`. |
| `execution_status` | `available` unless the provider is known down or the model id is known missing. |

Verification source:

- Gemini: `GET /models`, names with the `models/` prefix removed.
- Groq: `GET /models`, `data[].id`.
- xAI: `GET /models`, `data[].id`.
- Hugging Face: the existing Hub `inferenceProviderMapping` validation. A model in the catalogue with a successful check is `verified`.

Rules:

- No generation request is used for verification.
- An API key alone never marks a model verified.
- A failed metadata call leaves the model `unverified`; it does **not** mark it unavailable.
- A successful metadata call that does not list the configured id marks it `unavailable`.
- Results are cached in memory with `provider_health_ttl_seconds` (300 s by default) and are refreshed by the provider health check.
- Ordinary model listing never waits for verification.
- Hugging Face models are marked `unavailable` only when they are absent from the validated catalogue.

Provider health responses now include `model_verified` and per-model
`verification_status`.

---

## 7. Frontend consistency fixes

- Empty-catalogue text now names `XAI_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, and `HF_TOKEN` with `HF_HOSTED_ENABLED=true`, and says that the local Qwen model remains available.
- Settings now appends the local Qwen entry to the model list, with duplicate-id protection. No second selector was added.
- `LOCAL_MODEL_INFO.provider` is now `LOCAL_MODEL_PROVIDER` (`browser-local`), the same value saved on assistant messages.
- Selecting a guest or remote conversation restores its model when the current list contains it. A retired model id is ignored, so selection cannot break.
- Settings and Image Studio read `image_model_label` (falling back to `image_model`) from `GET /api/v1/config/public` instead of hardcoding FLUX text.
- `PublicConfig` gained optional `image_model` and `image_model_label`. No secret is exposed: only the public model id and label.

The UI was not visually reviewed in this phase. These are text and label
changes; the build and typecheck pass, but the pages were not opened.

---

## 8. Exact test commands and results

### Backend

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -o addopts="" -q
```

Result: **181 passed, 1 skipped, 0 failed** in ~12 s.

Skipped: `tests/test_ocr.py:79` — "Tesseract binary is not installed".
Warning: one `fitz` FutureWarning (PyMuPDF deprecation), pre-existing.

Focused runs:

```bash
./.venv/Scripts/python.exe -m pytest -o addopts="" -q tests/test_huggingface.py tests/test_phase3_reliability.py
# 72 passed

./.venv/Scripts/python.exe -m pytest -o addopts="" -q tests/test_provider_regression.py tests/test_xai.py
# 8 passed

./.venv/Scripts/python.exe -m compileall -q app
# COMPILE_OK
```

New coverage:

- allowlist mixed valid/invalid entries, invalid provider pin, duplicates;
- catalogue survives a Hub outage but is replaced by rejected metadata;
- background refresh returns immediately, starts once for five simultaneous calls, fresh cache skips discovery, no credentials skip discovery;
- router timeout keeps the catalogue and reports `last_error`;
- timeout, connect error, 401/403/404/429/500/503/400 for each of Gemini, Groq and xAI;
- partial stream interruption after one delta for each of the three;
- no secret in messages or logs;
- `empty_response` for all three;
- verified / unavailable / unverified metadata states;
- metadata endpoint path contains no `/chat/completions`;
- `/api/v1/models` answers while a 30 s discovery is still running;
- public config exposes the safe image model id and label.

### Frontend

```bash
cd frontend
npm ci
npm ls --depth=0
npm test
npm run lint
npm run typecheck
npm run build
```

Results:

- `npm ci`: **success**, 641 packages added, 0 vulnerabilities, 0 audit problems.
- `npm ls --depth=0`: exit 0, no invalid, missing or extraneous package. (`npm ls --all` reports only optional platform binaries such as `@img/sharp-*`, which is normal on Windows.)
- `npm test`: **42 passed** in 4 files (local-inference 26, guest-store 7, stream 6, brand 3).
- `npm run lint`: exit 0.
- `npm run typecheck`: exit 0.
- `npm run build`: exit 0, Next.js 16.5.1, 8 static routes.

Automated tests use mocked HTTP only. No live provider was contacted and no
paid inference was performed.

Local API probe (no credentials, then a placeholder key):

- `GET /api/v1/models` returned `200` in 6–7 ms with `models: []` and the full `hosted_discovery` metadata when no provider was configured.
- With `GEMINI_API_KEY=probe-key`, the model entry contained `configured: true`, `provider_available: null`, `model_verified: false`, `verification_status: "unverified"` and `execution_status: "available"`.
- `GET /api/v1/config/public` returned `image_model` and `image_model_label`.
- The placeholder key did not appear in either response.

---

## 9. Remaining bugs and limitations

1. **Hugging Face vision detection** still reads `architecture.input_modalities`, which Hub model metadata often omits. Task names still detect most vision models. Low severity.
2. **No backend dependency lock.** `requirements.txt` uses ranges. Unrelated to this phase, still a reproducibility gap.
3. **Local model repo is not pinned to a revision.** The browser downloads `onnx-community/Qwen2.5-0.5B-Instruct` without a commit pin.
4. **Cold start race.** After boot, the first `/api/v1/models` call can return before the initial background discovery finishes. The hosted list appears after the refresh; `hosted_discovery.refreshing` shows this. This is the deliberate trade-off for a non-blocking endpoint.
5. **Verification needs a health refresh.** Listing does not trigger verification. A model stays `unverified` until the provider health check runs and its TTL allows a re-check. This avoids automatic network calls on every listing.
6. **HF-specific error codes remain.** Hugging Face still returns `hf_timeout` and `hf_stream_interrupted` rather than `provider_timeout`/`provider_unavailable`. This is intentional compatibility; Gemini, Groq and xAI use the shared codes.
7. **Duplicate allowlist entries with different pins.** The first entry wins. A later `model@other-provider` for the same model is ignored.
8. **No live verification of any provider.** No credentials and no paid-call approval were used, so all provider behaviour is mock-verified.
9. **UI not visually reviewed.** Text and label changes compile, but the pages were not opened.

---

## 10. Security implications

- Provider errors now carry stable codes and generic messages. No stack trace, token, authorization header, request body or signed URL is added to a response or log.
- Verification and discovery log only provider names, status codes and stable codes.
- `last_error` in `hosted_discovery` is a code such as `hf_timeout`, never raw upstream text.
- Rejected allowlist entries are truncated to 120 characters. Allowlist entries are model ids, not secrets, but the limit still prevents large values in metadata.
- Public config exposes only `image_model` and `image_model_label`. Cloudflare credentials remain server-side.
- No new endpoint was added. `?refresh=true` reuses the existing operator intent, and it is not authenticated today (same as the existing health refresh).
- Verification uses metadata endpoints only. It cannot spend inference credit.
- No secret was read, printed or committed. No `.env` file was created or changed.

---

## 11. Deployment and environment changes

No new environment variable is required. No variable value changed. No migration
was added.

Changes that a deployment will observe:

- `GET /api/v1/models` answers from cache and refreshes Hugging Face in the background.
- `GET /api/v1/models?refresh=true` is a new optional query for an explicit refresh.
- Model objects gain `provider_available`, `model_verified`, `verification_status` and `execution_status`.
- `hosted_discovery` gains `stale`, `refreshing` and `last_error`.
- `GET /api/v1/config/public` gains `image_model` and `image_model_label`.
- Provider health gains `model_verified` and per-model `verification_status`.

All new fields are additive, so older frontends keep working.

---

## 12. Recommended next phase

1. Pin the browser-local Hugging Face repo to a revision and record its size and checksum in the UI.
2. Add a backend dependency lock (for example `pip-compile` output) so image builds are reproducible.
3. Improve HF vision detection with a second metadata signal, such as the model pipeline tag or processor config.
4. Add a small, explicit "Verify models" action in Settings that calls the existing metadata checks, so operators can see `verified` without waiting for a TTL.
5. Make the cold-start refresh observable in the UI ("Hosted models are refreshing…") so the first page load is clear.
6. Add a scheduled background refresh (still single-flight) so a long-idle service does not wait for the first request.
7. With operator approval and credentials, run the documented opt-in live checks once and record the exact date and model ids.

---

## Statement on clean installation and production build

A clean `npm ci` from the committed `package.json` and `package-lock.json`
succeeds (641 packages, 0 vulnerabilities). `npm ls`, `npm test`, `npm run lint`,
`npm run typecheck` and `npm run build` all succeed. The Next.js 16.5.1
production build completes with 8 static routes.

This confirms install, type, test and build correctness. It does not prove live
provider inference: no provider was contacted in this phase.
