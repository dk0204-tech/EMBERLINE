# Emberline Model Inventory, Provider Validation and Execution Audit

Audit date: 2026-12-14
Repository: `C:\Users\ADMIN\Documents\GitHub\EMBERLINE`
Branch: `main`
Commit: `dd73bb2bc61ce267fe80df821e81cd8e4499b297` — "Add Hugging Face hosted inference (2026-12-14 08:48:31 +0530)"
Working tree at start: clean except untracked Windows artifact `nul`.
Scope: read-only inspection, mocked tests, local build checks. No production configuration was read or changed. No paid inference request was made.

---

## 1. Executive summary

Emberline implements six concrete model entries plus one open-ended Hugging Face hosted slot:

- Google Gemini (1 configurable entry)
- xAI Grok (1 configurable entry)
- Groq text and vision (2 entries)
- Browser-local Qwen2.5-0.5B-Instruct (1 entry, WebGPU/WASM)
- Cloudflare Workers AI FLUX.2 Klein 4B (1 image entry)
- Hugging Face Inference Providers (dynamic: 0 or more validated allowlisted models)

In the audited environment, **zero** cloud providers and **zero** image providers are configured. The backend model API returns **0 models**, confirmed by a real local request. No API key is present in `backend/.env` (the file does not exist). Hugging Face hosted mode is off by default.

All automated checks pass:

- Backend: 147 passed, 1 skipped, 0 failed (skipped because Tesseract is not installed).
- Frontend: 40 passed, 0 failed.
- Lint, typecheck and production build: exit 0.

No model was verified with a live inference call in this audit. Every adapter is covered by mocked transport tests. The browser-local model was not run in a browser during this audit, and no model weights were downloaded.

The main risk is not a broken adapter. It is that model IDs and provider availability are never verified, so a configured but retired model is still listed as usable. Three adapters also lack timeout/transport error mapping, and one malformed Hugging Face allowlist entry disables the whole hosted catalogue.

---

## 2. Repository state audited

| Item | Value |
| --- | --- |
| Branch | `main` |
| Commit | `dd73bb2bc61ce267fe80df821e81cd8e4499b297` |
| Commit subject | Add Hugging Face hosted inference |
| Backend framework | FastAPI, Python 3.12 (Docker image) |
| Frontend framework | Next.js 16.5.1, React 19, TypeScript 5.7 |
| Local inference library | `@huggingface/transformers` ^4.3.2 |
| Test runner (backend) | pytest 8, `asyncio_mode = auto` |
| Test runner (frontend) | Vitest 4, jsdom |

---

## 3. Complete provider inventory

| Provider | Adapter | Endpoint | Auth | Streaming | Cancellation | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Google Gemini | `backend/app/providers/gemini.py` | `generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse` | `x-goog-api-key` | SSE | Response closed with generator | IMPLEMENTED, NOT CONFIGURED |
| Groq | `backend/app/providers/groq.py` | `api.groq.com/openai/v1/chat/completions` | Bearer | SSE | Response closed with generator | IMPLEMENTED, NOT CONFIGURED |
| xAI | `backend/app/providers/xai.py` | `api.x.ai/v1/chat/completions` | Bearer | SSE | Response closed with generator | IMPLEMENTED, NOT CONFIGURED |
| Hugging Face Inference Providers | `backend/app/providers/huggingface.py` | `router.huggingface.co/v1/chat/completions` | Bearer (`HF_TOKEN`) | SSE | Response closed with generator | IMPLEMENTED, NOT CONFIGURED |
| Browser-local Qwen | `frontend/lib/local-inference/*` | Hugging Face Hub + ONNX Runtime Web in a Worker | none (browser) | Token stream from `TextStreamer` | `InterruptableStoppingCriteria` + abort signal | VERIFIED BY MOCK TEST, no live browser run |
| Cloudflare Workers AI | `backend/app/providers/images.py` | `api.cloudflare.com/client/v4/accounts/{id}/ai/run/{model}` | Bearer | no (single JSON response) | HTTP timeout only | IMPLEMENTED, NOT CONFIGURED |
| OCR (not an AI model) | `backend/app/services/ocr.py` | local Tesseract 5 | n/a | no | timeout | IMPLEMENTED, engine missing locally |

No OpenAI, Anthropic, Mistral, Cohere, Replicate, Ollama, DeepSeek, Perplexity, Bedrock, Vertex or Azure integration exists. The only "openai" strings are Groq's OpenAI-compatible URL and the Groq model ID `openai/gpt-oss-120b`.

Document retrieval uses local lexical scoring, not an embedding model (`backend/app/services/document_index.py`). No vector model is implemented.

---

## 4. Complete model inventory table

Limits are the values explicitly declared in code or config. "UNKNOWN" means no value is defined and no live check was made.

| # | Display name | Public ID | Provider | Upstream / provider model ID | Mode | Tasks | Stream | Context / output | Registration | Enabled now | Provider configured | Mock test | Live verified | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Gemini · `gemini-3.8-flash` | `gemini-3.8-flash` (`GEMINI_MODEL`) | Gemini | same | cloud | text, vision (declared) | yes | 1,048,576 / 8,192 | config-driven allowlist (`router.py:_gemini_models`) | no | no | yes (streaming) | no | IMPLEMENTED, NOT CONFIGURED |
| 2 | Grok · `grok-4.7` | `grok-4.7` (`XAI_MODEL`) | xAI | same | cloud | text, vision by name prefix | yes | 500,000 / 16,384 | config-driven allowlist (`router.py:_xai_models`) | no | no | yes (6 tests) | no | IMPLEMENTED, NOT CONFIGURED |
| 3 | Groq · text | `groq-text` | Groq | `openai/gpt-oss-120b` | cloud | text | yes | 131,072 / 8,192 | allowlisted; upstream from env (`router.py:_groq_models`) | no | no | yes (streaming) | no | IMPLEMENTED, NOT CONFIGURED |
| 4 | Groq · vision | `groq-vision` | Groq | `qwen/qwen3.8-27b` | cloud | text, vision | yes | 131,072 / 8,192 | allowlisted; upstream from env | no | no | yes (routing) | no | IMPLEMENTED, NOT CONFIGURED |
| 5 | Hugging Face · `<org/model>` | `hf:<org/model>` | Hugging Face + downstream provider | `<org/model>:<provider>`; provider model id kept as `provider_model_id` | hosted | text; vision if mapping says so | yes | from mapping, else 32,000 / 4,096 | dynamic discovery + explicit allowlist | no | no | yes (38 tests) | no | IMPLEMENTED, NOT CONFIGURED |
| 6 | Local · Qwen2.5 0.5B Instruct | `local:qwen2.5-0.5b-instruct` | browser-local | `onnx-community/Qwen2.5-0.5B-Instruct` (no revision pin) | local | text | yes | 4,096 / 256 | hardcoded (`frontend/lib/local-inference/model-config.ts`) | offered in UI | n/a | yes (24 tests, fake runner) | no | VERIFIED BY MOCK TEST |
| 7 | Cloudflare · FLUX.2 Klein 4B | not exposed (no selector) | Cloudflare | `@cf/black-forest-labs/flux-2-klein-4b` | image | image generation | no | 1024×1024 max per ratio; max 12 MB, 40 MP validated | hardcoded default, env-overridable | no | no | yes (17 tests) | no | IMPLEMENTED, NOT CONFIGURED |

Notes:

- Upstream IDs for rows 1–4 are configured defaults. Their existence at the provider was not verified. The health endpoint deliberately reports `model_verified: false` (`backend/app/providers/router.py:312` and `:330`).
- Row 5 has no fixed count. The number of hosted models equals the validated entries in `HF_HOSTED_ALLOWED_MODELS`.
- Row 6 runs in the browser. It appears in the composer even when the backend returns no models (`frontend/components/chat/ChatWorkspace.tsx:107-108`).

---

## 5. Separate model counts A–I

These are separate, non-additive counts, measured in this audit.

| Count | Meaning | Value | Evidence |
| --- | --- | --- | --- |
| A | Models implemented in code | **6 concrete entries + 1 dynamic HF slot** | Adapters and router |
| B | Models currently configured in this environment | **0 cloud, 0 image; 1 local offered without server config** | `Settings()` probe: all keys false, HF off, Cloudflare unset |
| C | Models returned by the backend model API | **0** | `GET /api/v1/models` → `{"models": []}`, `default: null` |
| D | Models discovered from Hugging Face (live call) | **0** | Not enabled; no live discovery call was made |
| E | Models passing real compatibility/availability validation | **0** | No configured provider, so no real model was validated |
| F | Models that passed mocked execution tests | **6 integration paths** (Gemini, Groq, xAI, HF, local engine, Cloudflare image); these are test fixtures, not 6 real provider models | pytest + vitest results below |
| G | Models that successfully generated a real response | **0** | No credentials; no paid requests |
| H | Local models that can actually run in the browser | **0 verified**, 1 candidate | No browser run and no model download in this audit |
| I | Image-generation models that can actually generate | **0 verified**, 1 implemented | No Cloudflare credentials |

Do not add A–I together. They answer different questions.

---

## 6. Provider-by-provider validation results

### 6.1 Gemini

- Configuration: `GEMINI_API_KEY`, `GEMINI_MODEL` (`backend/app/core/config.py:16-17`). Configured check is a non-empty key.
- Auth: `x-goog-api-key` header (`gemini.py:86-89`). A rejected key maps to `provider_auth_failed`.
- Request: `contents[]` with roles mapped to `user`/`model`, system instruction separate, images as `inlineData` (`gemini.py:32-56`). Temperature 0.7, topP 0.95, `maxOutputTokens` 8192 are hardcoded.
- Response: SSE `data:` frames, candidate parts concatenated. Safety finish reasons map to `content_filtered`. An empty stream raises `empty_response`.
- Timeout: client timeout is `REQUEST_TIMEOUT_SECONDS` (default 90). **There is no `httpx.TimeoutException`/`httpx.TransportError` mapping**, so a timeout becomes a generic `internal_error` in the chat stream (`gemini.py:79-125`).
- Rate limit: 429 → `provider_rate_limited`.
- Invalid model: a 404/400 becomes `provider_error` with status 502, not a clear `model_not_available`.
- Vision: declared for the configured model without checking the model name.
- Cross-provider fallback: none inside the adapter.
- Secret leakage: no key is logged. Tests assert the API response does not contain the key (`backend/tests/test_health.py`).
- Test evidence: streaming only (`backend/tests/test_provider_regression.py::test_gemini_streaming_is_unchanged`). Error mapping is untested for this adapter. Status: **VERIFIED BY MOCK TEST** (happy path), **IMPLEMENTED, NOT CONFIGURED**.

### 6.2 Groq

- Configuration: `GROQ_API_KEY`, `GROQ_TEXT_MODEL`, `GROQ_VISION_MODEL` (`config.py:23-25`).
- Auth: Bearer (`groq.py:83`). 401/403 → `provider_auth_failed`.
- Request: OpenAI chat format, images as `data:` URLs. Temperature 0.7 and 8192 max tokens are hardcoded.
- Response: SSE deltas concatenated. No `finish_reason`/content-filter handling, no empty-response guard inside the adapter (`groq.py:61-110`).
- Timeout: client timeout only. **No timeout or transport error mapping.** A network failure escapes as a raw `httpx` error.
- Rate limit: 429 → `provider_rate_limited`.
- Invalid model: any non-200 other than 429/401/403 → `provider_error` (502), including model-not-found.
- Vision: `groq-vision` is always advertised as vision-capable. The model ID is not verified.
- Secret leakage: none found.
- Test evidence: one streaming regression (`test_groq_streaming_is_unchanged`); the router tests cover public IDs and vision rejection. Error mapping is untested. Status: **VERIFIED BY MOCK TEST** (happy path).

### 6.3 xAI

- Configuration: `XAI_API_KEY`, `XAI_MODEL`, `XAI_BASE_URL` (`config.py:11-13`).
- Auth: Bearer. 401/403 → `provider_auth_failed`; 404 → `model_not_available`; 429 → `provider_rate_limited` (`xai.py:70-86`).
- Request: OpenAI chat format, system message, data-URL images, `max_tokens` 16,384.
- Response: SSE deltas, `content_filter` finish reason → `content_filtered`, empty stream → `empty_response`.
- Timeout: client timeout only. **No timeout/transport mapping** (`xai.py:88-140`).
- Capabilities: vision is inferred from the model-name prefix `grok-3`/`grok-4` (`xai.py:142-151`). This is a heuristic, not provider metadata.
- Secret leakage: no key logged; errors contain only a generic message.
- Test evidence: 6 tests (`backend/tests/test_xai.py`): streaming, auth header, vision payload, unconfigured, 429, health, capabilities. No timeout test. Status: **VERIFIED BY MOCK TEST**.

### 6.4 Hugging Face hosted inference

- Configuration: `HF_TOKEN`, `HF_HOSTED_ENABLED`, `HF_HOSTED_ALLOWED_MODELS`, `HF_HOSTED_DEFAULT_MODEL`, `HF_HOSTED_REQUEST_TIMEOUT`, plus sampling/token settings (`config.py:29-39`).
- A provider is configured only when the switch is `true`, the token is non-empty and the allowlist is non-empty (`config.py:104-105`).
- Request: `POST https://router.huggingface.co/v1/chat/completions`, model `org/model:provider`, OpenAI messages, data-URL images, `temperature`, `top_p`, `max_tokens` (`huggingface.py:432-455`).
- Auth: Bearer token on both the router and the Hub metadata call. No token appears in messages or logs; tests assert this.
- Errors: 401/403 auth, gated model, 402/credit wording, 404, 429, unsupported parameter, other 4xx, 5xx, timeout (`hf_timeout`), transport failure before text (`provider_unavailable`), transport failure after text (`hf_stream_interrupted`), stream-embedded errors, empty stream (`huggingface.py:287-337`, `:516-540`).
- Cancellation: closing the async generator closes the HTTP response (`huggingface.py:487-490`); tested by `test_closing_the_stream_cancels_the_upstream_request`.
- Non-streaming: `generate_response` posts `stream: false` and validates `choices[0].message.content`.
- Vision: `image_types` are set only when discovery marks the model as vision-capable.
- Status: **VERIFIED BY MOCK TEST**; **IMPLEMENTED, NOT CONFIGURED** locally.

### 6.5 Browser-local Qwen (see section 8)

- No backend endpoint is used. `useChat` branches on the local ID and calls `streamLocalChat` (`frontend/hooks/useChat.ts:101-147`).
- The model is text-only; image and document controls are blocked or warned.
- Status: **VERIFIED BY MOCK TEST** for the engine/client; real browser execution **UNKNOWN** in this audit.

### 6.6 Cloudflare Image Studio (see section 9)

- No model selector. The server model comes from `CLOUDFLARE_IMAGE_MODEL`, default `@cf/black-forest-labs/flux-2-klein-4b`.
- The provider sends multipart fields `prompt`, `width`, `height` and validates base64 JPEG/PNG/WebP output with size, pixel and dimension checks.
- Status: **VERIFIED BY MOCK TEST**; **IMPLEMENTED, NOT CONFIGURED**.

### 6.7 No accidental cross-provider fallback

- The router returns only allowlisted models and resolves a provider from the catalogue (`router.py:190-240`).
- Fallback is disabled unless `ALLOW_PROVIDER_FALLBACK=true` and the client sends `allow_fallback: true`; it is labelled with `warning` and `provider` SSE events (`backend/app/api/routes/chat.py:206-244`).
- Tests: `test_fallback_is_off_by_default_and_opt_in_otherwise`, `test_disabled_gemini_is_not_silently_replaced`, `test_unknown_model_is_not_silently_replaced`.
- Result: no unlabelled fallback found.

---

## 7. Hugging Face discovery findings

Implementation: `backend/app/providers/huggingface.py`; registry integration: `backend/app/providers/router.py:71-127`.

1. **Allowlist parsing** (`huggingface.py:104-136`): comma-separated `org/model` or `org/model@provider`. IDs are validated by regex; duplicates are removed. An invalid entry raises `hf_invalid_model_id` and discovery returns no models. This is fail-closed.
2. **Provider mapping validation** (`huggingface.py:180-285`): reads `inferenceProviderMapping` from `https://huggingface.co/api/models/{id}?expand[]=inferenceProviderMapping`. Requires a `live` entry, a supported task (`conversational`, `text-generation`, `text2text-generation`, `image-text-to-text`), a valid `providerId`, and rejects `gated` models and `unknown`/`other` licences.
3. **Provider pinning** (`huggingface.py:88-93`, `:241-251`): public ID is `hf:<org/model>`; the request model is `<org/model>:<provider>`. The downstream `providerId` is stored in metadata but is not used as the router model string. This matches the documented router syntax.
4. **Task and gated validation**: task is checked per provider entry. The `gated` flag is checked on the model payload. If the Hub omits `gated`, discovery may accept a gated model; the runtime 403 → `hf_model_gated` path covers that case.
5. **Licence validation**: `cardData.license` or a `license:` tag is used. `unknown` and `other` are rejected. Missing licence metadata is accepted as `unspecified` because the operator explicitly allowlisted the model.
6. **Pagination**: not applicable. Discovery fetches one model per allowlist entry; it never lists the Hub catalogue. No mass scraping exists.
7. **Refresh and caching**: catalog TTL is `PROVIDER_HEALTH_TTL_SECONDS` (default 300, minimum 30) (`router.py:271-285`). Startup discovery runs once (`backend/app/main.py:24-27`); `/api/v1/models` refreshes when stale; `/api/v1/health/providers?refresh=true` forces a refresh. One refresh runs at a time via a provider lock.
8. **One invalid entry blocks the catalogue**: **yes**. `parse_allowed_models` raises before any model is registered, so all hosted models disappear and `hosted_discovery.errors` contains `{"configuration": "hf_invalid_model_id"}`. Confirmed by `test_discovery_rejects_invalid_allowlist_entry`. This is safe but coarse.
9. **Discoverable but not executable**: a model can pass discovery and still fail at run time for insufficient credits (402), a gated model not reported by the Hub payload, a provider outage, or the account not enabling that provider. No live test was possible.
10. **Live discovery count**: **not measured**. `HF_HOSTED_ENABLED=false`, no token, no allowlist. No live Hub call was made by this audit. Unit tests use synthetic mappings only.

Additional observations:

- Vision detection also reads `architecture.input_modalities` (`huggingface.py:170-177`), but that field is a router `/v1/models` field, not a normal Hub model-info field. In practice, vision detection relies on the mapping task being `image-text-to-text`.
- The public API exposes `remote_id` (`org/model:provider`) and `provider_model_id` (downstream ID). These are not secrets, but they reveal provider selection.
- `hosted_discovery` is included in `/api/v1/models` even when hosted inference is disabled, with `enabled: false`.

---

## 8. Local Qwen validation findings

Files: `frontend/lib/local-inference/` (model-config, engine, client, worker, types) and `frontend/tests/local-inference.test.ts`.

| Requirement | Finding | Status |
| --- | --- | --- |
| Model configuration | `LOCAL_MODEL_REPO = onnx-community/Qwen2.5-0.5B-Instruct` (`model-config.ts:14`). Public ID `local:qwen2.5-0.5b-instruct`. | Present |
| Repository revision | **No revision pin**. Transformers.js downloads the repository default branch. | Gap |
| ONNX artifacts and quantization | Loaded through `pipeline('text-generation', repo, { device, dtype })` (`local-model.worker.ts:84-89`). WebGPU uses `q4`, WASM uses `q8` (`model-config.ts:24-30`). Artifact availability is not checked before load. | Relies on upstream |
| WebGPU detection | `navigator.gpu.requestAdapter()` must return an adapter (`model-config.ts:68-81`). | Present |
| WASM fallback | WebGPU is tried first, then WASM; both failures produce `local_init_failed` (`engine.ts:50-111`). Tested. | Present |
| Worker isolation | Dedicated module Worker created lazily; Transformers.js imported dynamically inside the worker (`local-model-client.ts:60-73`, `local-model.worker.ts:63-70`). | Present |
| Download progress | `progress_callback` is converted to 0..1 and sent to the UI (`engine.ts:88-101`, client `:129-145`). | Present |
| Failure handling | Load failure, both-backend failure, generation error, worker error, unsupported browser. | Present, tested |
| Browser caching | `env.useBrowserCache = true`; `isModelCached` checks Cache Storage `transformers-cache`. | Present, not live-tested |
| Streaming output | `TextStreamer` with `skip_prompt` and `skip_special_tokens`. | Present, fake-runner tested |
| Cancellation | `InterruptableStoppingCriteria.interrupt()` on cancel; abort signal in the client; cancellation while loading is queued (`engine.ts:118-131`). | Present, tested |
| Memory/resource cleanup | `dispose` drops the pipeline, terminates the worker, and is called when leaving local mode (`ChatWorkspace.tsx:112-115`). Weights stay in Cache Storage. | Present |
| Compatibility checks | Worker support and WebGPU adapter are checked. No check for available memory/storage before a ~400 MB download. | Partial |

Local model limits: 4096-token context declared, 256 new tokens, 12 messages / 6000 characters trimmed on the UI thread (`model-config.ts:32-38`). Temperature 0.7, top_p 0.9, top_k 40, repetition penalty 1.15.

No browser test was run. No model weights were downloaded. Browser execution is **UNKNOWN** for this audit.

---

## 9. Cloudflare image-generation findings

Files: `backend/app/providers/images.py`, `backend/app/api/routes/images.py`, `frontend/components/image-studio/ImageStudio.tsx`.

- Model: `@cf/black-forest-labs/flux-2-klein-4b`, configurable with `CLOUDFLARE_IMAGE_MODEL`.
- Request: multipart form with `prompt`, `width`, `height`; Bearer token; no `num_steps` (the model's four steps are fixed).
- Ratios: 1:1 1024×1024, 16:9 1024×576, 9:16 576×1024, 4:3 1024×768, 3:4 768×1024 (`images.py:11-17`).
- Response: `result.image` base64 must be a string, then decoded and validated. MIME must be JPEG/PNG/WebP; size ≤ 12 MB; ≤ 40 megapixels; max side ≤ 12,000 (`image_validation.py`).
- Errors: 429 quota → `image_quota_exhausted`, 401/403 → `image_auth_failed`, timeout → `image_timeout`, other → `image_provider_error`.
- Persistence: private Supabase Storage upload and signed URL; failures degrade to a returned image without a gallery entry. Idempotency, fingerprint, leases, history and deletion are intact.
- UI: no model selector. The label "FLUX.2 Klein 4B" is hardcoded in `ImageStudio.tsx:176` and `SettingsPanel.tsx:381`, so it goes stale if the env model changes.
- Status: **VERIFIED BY MOCK TEST**; **IMPLEMENTED, NOT CONFIGURED**. No real image was generated.

---

## 10. Backend/frontend consistency

| Check | Finding |
| --- | --- |
| `GET /api/v1/models` | Returns models plus `hosted_discovery`. Locally returns 0 models. Frontend reads `data.models` and `data.default` (`ChatWorkspace.tsx:148-165`). |
| `GET /api/v1/health/providers` | Returns all four chat providers plus discovery state. Frontend settings panel renders each provider and its models (`SettingsPanel.tsx:320-350`). |
| `GET /api/v1/config/public` | No secrets. `image_generation_enabled` only reflects Cloudflare env presence. |
| Chat selection | Composer lists every backend model plus Local Qwen (`ChatWorkspace.tsx:107-108`, `Composer.tsx:244-258`). Changing the model clears local notices and document attachments for local mode. |
| Local selection | Routed entirely in the browser; never calls the chat endpoint. Local is shown even when the backend catalogue is empty. |
| Image model selection | No selector. The backend decides; the UI label is hardcoded. |
| Missing UI text | The empty-catalogue error still names only `XAI_API_KEY`, `GEMINI_API_KEY` and `GROQ_API_KEY` (`ChatWorkspace.tsx:156`). Hugging Face and local are not mentioned. |
| Settings model list | Uses backend `models` only (`SettingsPanel.tsx:361`), so Local Qwen is missing there even though it is selectable in chat. |
| Provider label mismatch | Catalogue entry says `provider: 'browser'` (`model-config.ts:48`); saved messages use `browser-local` (`model-config.ts:11`). |
| Conversation model restore | Selecting a saved conversation does not restore its stored model; the current selection remains. |

Models listed but not executable:

- Any configured Gemini/Groq/xAI model whose upstream ID is retired. The router lists it, health marks `model_verified: false`, and the first request fails. This is the largest "listed but unusable" risk.
- Hugging Face models that pass discovery but later fail on credits, gating or provider outage.
- Local Qwen on a browser without Worker support, offline, or with a failed ~400 MB download. It is always listed.
- A model selected without a provider key cannot happen from the API, because its catalogue entry is absent.

Models executable but not listed:

- None found. The local model is listed in chat. Hugging Face models appear only after validation, by design.

---

## 11. Test commands and exact results

All commands were run on 2026-12-14 in the audited workspace.

### Backend

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -o addopts="" -q
```

Result: **147 passed, 1 skipped, 0 failed** in 8.11 s (7.71 s on the repeat run with skip reasons). Warning: `PyMuPDF` `fitz` FutureWarning from the installed library. Skipped test: `tests/test_ocr.py:79` — "Tesseract binary is not installed".

Collected per file:

| File | Tests |
| --- | --- |
| test_auth.py | 5 |
| test_backfill_images.py | 12 |
| test_chat_stream.py | 8 |
| test_concurrency.py | 5 |
| test_context.py | 4 |
| test_conversations.py | 4 |
| test_document_index.py | 6 |
| test_health.py | 4 |
| test_huggingface.py | 38 |
| test_images.py | 17 |
| test_legacy_image_column.py | 2 |
| test_ocr.py | 9 |
| test_provider_regression.py | 2 |
| test_provider_routing.py | 6 |
| test_rate_limit.py | 4 |
| test_router.py | 6 |
| test_storage.py | 4 |
| test_uploads.py | 6 |
| test_xai.py | 6 |

Coverage gaps: Gemini and Groq error mapping, timeouts and vision payloads are not covered beyond one streaming test each. There is no live provider test and no image provider live test.

### Frontend

```bash
cd frontend
npm test
```

Result: **40 passed, 0 failed** across 4 files: `local-inference.test.ts` (24), `guest-store.test.ts` (7), `stream.test.ts` (6), `brand.test.ts` (3). Duration 4.18 s.

```bash
npm run lint
```

Result: exit 0, no warnings.

```bash
npm run typecheck
```

Result: exit 0.

```bash
npm run build
```

Result: exit 0. Next.js 16.5.1 compiled successfully; 8 static routes generated. No build warnings.

### API probe (local settings, no credentials)

```bash
cd backend
./.venv/Scripts/python.exe -c "... TestClient(app) GET /api/v1/models, /api/v1/health/providers, /api/v1/config/public ..."
```

Result:

- `/api/v1/models` → 200, `models: []`, `default: null`, `hosted_discovery.enabled: false`.
- `/api/v1/health/providers` → 200, all four providers `configured: false`, `model_verified: false`.
- `/api/v1/config/public` → 200, `image_generation_enabled: false`, `storage_enabled: false`, `persistence_enabled: false`.

### Tests not run and why

- Live Gemini, Groq, xAI, Hugging Face and Cloudflare calls: no credentials, paid requests require approval.
- Hugging Face live discovery: `HF_HOSTED_ENABLED=false`, no token, no allowlist.
- Browser-local model generation: requires a ~400 MB download and a real browser run; not approved in this audit.
- Docker image build: not run; the production Next.js build and Python tests were run instead.

---

## 12. Security findings

No secret value was printed, copied or logged during this audit.

| Area | Finding | Severity |
| --- | --- | --- |
| Secret handling | Provider keys live only in backend env. `backend/.env` is absent; `.env.example` files contain placeholders. | Good |
| Token in errors/logs | Provider adapters log status codes only. Tests assert the Gemini, HF and xAI tokens never appear in responses or logs. | Good |
| Public metadata | `/api/v1/models` and `/api/v1/health/providers` are unauthenticated and expose upstream model IDs, provider names and discovery errors. No credentials. | Low |
| CORS | Explicit allowlist from `FRONTEND_ORIGINS`. If unset, the default is `http://localhost:3000`; production must set it. `render.yaml` marks it `sync: false`. | Medium (deployment) |
| Rate limiting | Chat, OCR and image routes use the durable or local limiter. `/api/v1/models` and health routes are not limited. A stale HF catalogue can trigger an outbound discovery call from `/api/v1/models`. | Low |
| Request timeouts | Chat 90 s, HF 60 s, images 120 s, OCR 60 s. Gemini/Groq/xAI timeouts are not converted to provider errors. | Medium |
| Input validation | Chat messages limited to 60 with 100k characters each; body limit 13 MB; uploads checked by magic bytes, size, page count and pixels. | Good |
| Model allowlisting | The router only resolves catalogue IDs. Unknown or disabled models return `model_not_available`. No arbitrary remote ID is accepted. | Good |
| RLS | Migrations enable row-level security on profiles, conversations, messages, images, preferences, usage, documents, chunks, rate counters, leases and jobs. | Good (not live-tested) |
| Container | Runs as non-root user `appuser`. `--forwarded-allow-ips='*'` trusts forwarded headers; acceptable behind Render, risky if exposed directly. | Low |
| Dependencies | Frontend has `package-lock.json`. Backend `requirements.txt` uses ranged minimums with no lock file, so image builds are not reproducible. | Low |
| Local model supply chain | The browser downloads model artifacts from the Hub without a revision pin. CSP allows `huggingface.co`, `*.hf.co`, `cdn-lfs-us-1.hf.co`, `cdn.jsdelivr.net`. | Low |
| Provider fallback | Off by default. When enabled it is labelled. No silent substitution. | Good |

---

## 13. Bugs and severity ratings

| # | Severity | Finding | File and line |
| --- | --- | --- | --- |
| 1 | Medium | Groq, Gemini and xAI do not map connection timeouts or transport failures. A timeout becomes a generic `internal_error` instead of `provider_timeout`/`provider_unavailable`. | `backend/app/providers/groq.py:61-110`; `gemini.py:79-125`; `xai.py:88-140` |
| 2 | Medium | Configured model IDs are never verified. Health reports `available` after a key ping and always `model_verified: false`. A retired model is listed but fails on first use. | `backend/app/providers/router.py:312`, `:330` |
| 3 | Medium | One malformed Hugging Face allowlist entry disables the entire hosted catalogue (fail-closed, but coarse). | `backend/app/providers/huggingface.py:104-136`, `:619-624` |
| 4 | Medium | `/api/v1/models` can block for up to 25 s while Hugging Face discovery runs. It is public and unauthenticated. | `backend/app/providers/router.py:271-285`; `backend/app/api/routes/meta.py:31-34` |
| 5 | Low | Hugging Face vision detection reads `architecture.input_modalities`, which is not a normal Hub model-info field; it effectively depends on the mapping task. | `backend/app/providers/huggingface.py:170-177`, `:266-268` |
| 6 | Low | Groq has no empty-response, content-filter or SSE error handling inside the adapter. An empty stream is only caught by the chat route. | `backend/app/providers/groq.py:61-110` |
| 7 | Low | Gemini returns `provider_error` (502) for an unknown model instead of `model_not_available` (400). | `backend/app/providers/gemini.py:65-77` |
| 8 | Low | UI error text omits Hugging Face and the local model when no cloud model is configured. | `frontend/components/chat/ChatWorkspace.tsx:156` |
| 9 | Low | Image model label is hardcoded as FLUX.2 Klein 4B instead of using the configured model. | `frontend/components/image-studio/ImageStudio.tsx:176`; `frontend/components/settings/SettingsPanel.tsx:381` |
| 10 | Low | Local Qwen is absent from the Settings "Model list" because that list uses only backend models. | `frontend/components/settings/SettingsPanel.tsx:361` |
| 11 | Low | Local provider label mismatch: `browser` in the catalogue, `browser-local` in saved messages. | `frontend/lib/local-inference/model-config.ts:11`, `:48` |
| 12 | Low | No revision pin for the local model repository; upstream changes can alter behaviour or artifact names. | `frontend/lib/local-inference/model-config.ts:14` |
| 13 | Low | Selecting a saved conversation does not restore the model that produced it. | `frontend/components/chat/ChatWorkspace.tsx:257-279` |
| 14 | Info | Untracked Windows artifact `nul` at repository root. | repository root |
| 15 | Info | Backend dependencies are ranged with no lock file. | `backend/requirements.txt` |

No bug caused a test failure. All findings are from inspection or are untested edge cases.

---

## 14. Models listed but unusable

1. **Any configured cloud model with a retired upstream ID** (Gemini, Groq text/vision, xAI). The router lists it because the key exists; health does not verify the model.
2. **Hugging Face models that pass discovery but fail at run time** due to insufficient credits, a gated model the Hub metadata omitted, or a provider outage.
3. **Local Qwen in an unsupported or offline browser**, or before its ~400 MB download completes. It is always selectable.
4. **A cloud model whose provider API is down.** It stays listed until a request fails; health is a separate cached check.

## 15. Models usable but not listed

- None found for chat.
- Local Qwen is usable in the composer but missing from the Settings model list (partial listing, not a missing model).
- Hugging Face models are intentionally absent until discovery validates them.

---

## 16. Environment variables that need configuration (names only)

Inference:

`GEMINI_API_KEY`, `GEMINI_MODEL`,
`XAI_API_KEY`, `XAI_MODEL`,
`GROQ_API_KEY`, `GROQ_TEXT_MODEL`, `GROQ_VISION_MODEL`,
`HF_TOKEN`, `HF_HOSTED_ENABLED`, `HF_HOSTED_ALLOWED_MODELS`, `HF_HOSTED_DEFAULT_MODEL`, `HF_HOSTED_REQUEST_TIMEOUT`, `HF_HOSTED_MAX_OUTPUT_TOKENS`, `HF_HOSTED_TEMPERATURE`, `HF_HOSTED_TOP_P`.

Images:

`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_IMAGE_MODEL`.

Platform:

`FRONTEND_ORIGINS`, `ALLOW_PROVIDER_FALLBACK`, `REQUEST_TIMEOUT_SECONDS`, `ALLOW_GUEST`.

Data:

`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_STORAGE_BUCKET`, `DATABASE_URL`.

Frontend (Vercel):

`NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`.

Do not put any inference key in Vercel or any `NEXT_PUBLIC_*` variable.

---

## 17. Manual verification steps

These steps require credentials and, for the image model and local model, explicit approval. They do not print keys.

### 17.1 Cloud chat provider (Gemini, Groq or xAI)

1. In `backend/.env`, set one provider key and its model variable. Keep `ALLOW_PROVIDER_FALLBACK=false`.
2. Restart the backend: `cd backend && ./.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000`.
3. `curl -s http://127.0.0.1:8000/api/v1/models` and confirm the model appears with `execution_mode: "cloud"`.
4. `curl -s http://127.0.0.1:8000/api/v1/health/providers` and confirm the provider is `configured: true`, `available: true`. Treat `model_verified: false` as unverified.
5. Send one message with streaming and confirm the `meta` event names the expected provider and model. Confirm a 429 or 401 test key produces a structured `error` event, not a stack trace.

### 17.2 Hugging Face hosted model

1. Set `HF_TOKEN`, `HF_HOSTED_ENABLED=true`, and one model in `HF_HOSTED_ALLOWED_MODELS`, for example `meta-llama/Llama-3.3-70B-Instruct` or `org/model@together`.
2. Check the account's Inference Providers credit and provider settings at `https://huggingface.co/settings/billing` before the first request.
3. Restart the backend. Startup performs discovery.
4. `curl -s 'http://127.0.0.1:8000/api/v1/health/providers?refresh=true'` and check the `huggingface` entry.
5. `curl -s http://127.0.0.1:8000/api/v1/models` and confirm `hosted_discovery.errors` is empty and the `hf:` model is present with `provider_model_id`.
6. Send one short prompt and confirm the `meta` provider is `huggingface` and the answer streams.
7. Test a 402/credit error by temporarily using an account without credit, if available, and confirm `hf_insufficient_credits`.

### 17.3 Cloudflare image model

1. Set `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_IMAGE_MODEL`.
2. Restart the backend. `GET /api/v1/config/public` should show `image_generation_enabled: true`.
3. Open `/images`, generate one 1:1 image, confirm the JPEG size is 1024×1024 and that the image appears in history after sign-in.
4. Repeat with 16:9 and confirm 1024×576.

### 17.4 Local Qwen in the browser

1. Run the production build locally: `cd frontend && npm run build && npm run start`. Open `http://localhost:3000/chat`.
2. Open DevTools → Network and Application → Cache Storage.
3. Select "Local · Qwen2.5 0.5B Instruct" in the composer.
4. Send one message. Approve the ~400 MB download when prompted by the network log. Confirm the status changes from detecting → downloading → ready (WebGPU or WASM).
5. Confirm tokens stream, the Stop button cancels, and partial text remains.
6. Reload the page and confirm the model starts from cache (`Local model ready from browser cache`).
7. Switch to a cloud model and confirm the worker is terminated (DevTools → Sources → Workers disappears) and GPU memory is released.
8. Test an image attachment in local mode: it must be refused with the text-only notice.
9. To test the WASM fallback, disable WebGPU in the browser flags or use a browser without WebGPU.

---

## 18. Prioritised next steps

1. **Add model verification** (Medium). Add an optional, cached provider model check, or a clear "unverified" label in the picker, so a retired model is not presented as usable. Keep it off by default to avoid paid calls.
2. **Normalise transport errors** in Gemini, Groq and xAI (Medium). Catch `httpx.TimeoutException` and `httpx.TransportError` and map them like the Hugging Face adapter.
3. **Make HF allowlist parsing per-entry tolerant** (Medium). Skip an invalid entry, record it in `hosted_discovery.errors`, and keep valid models. Optionally add an explicit "fail closed" flag.
4. **Avoid slow public metadata calls** (Medium). Serve the cached catalogue immediately and refresh discovery in the background; keep `?refresh=true` for explicit checks.
5. **Align UI text and metadata** (Low). Update the empty-catalogue message, read the image model name from config, include local Qwen in the Settings list, unify `browser`/`browser-local`, and restore a conversation's model when selected.
6. **Pin the local model revision** (Low). Add a revision constant and pass it to the pipeline to keep artifacts reproducible.
7. **Add backend error tests** for Gemini and Groq (Low). Cover 401, 429, timeout, model-not-found, empty stream and vision payloads.
8. **Lock backend dependencies** (Low). Produce a constraints or lock file for reproducible Docker builds.
9. **Remove `nul`** from the repository root locally (Info).

---

## 19. Concise summary for independent review

Emberline at commit `dd73bb2` (branch `main`) implements six concrete model entries plus a dynamic Hugging Face slot: Gemini `gemini-3.8-flash`, xAI `grok-4.7`, Groq text `openai/gpt-oss-120b`, Groq vision `qwen/qwen3.8-27b`, browser-local Qwen2.5-0.5B-Instruct (Transformers.js, `q4` WebGPU / `q8` WASM), and Cloudflare FLUX.2 Klein 4B for images. Hugging Face models are registered only from `HF_HOSTED_ALLOWED_MODELS` after validating the Hub `inferenceProviderMapping` (live provider, supported task, provider ID, gated flag, licence). Public IDs are `hf:<org/model>`; requests use `<org/model>:<provider>`.

In the audited environment no keys are configured: the backend API returns 0 models, and all four chat providers report `configured: false`. Automated checks pass: backend 147 passed / 1 skipped (Tesseract missing) / 0 failed; frontend 40 passed; lint, typecheck and Next.js production build pass. No live inference, image generation or browser-local generation was performed.

The adapters are protected by mocked tests, including Hugging Face mapping, discovery, streaming, errors, cancellation and secret-leak checks. Main risks: model IDs are never verified (`model_verified` is always false), Gemini/Groq/xAI do not map timeouts/transport errors, one malformed HF allowlist entry disables the whole hosted catalogue, and `/api/v1/models` can block up to 25 seconds on HF discovery. UI has minor inconsistencies: stale provider error text, hardcoded FLUX label, local model missing from the Settings list, and `browser` vs `browser-local` provider labels. No unlabelled cross-provider fallback exists. No secrets are exposed in API responses or logs.
