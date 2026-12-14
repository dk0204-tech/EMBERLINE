# Emberline Phase 4 — Hugging Face Model Hub report

Date: 2026-12-14. Branch: `main`. Base commit: `259ce81` (`Harden model discovery and verification status`). Phase 4 changes are uncommitted, as requested.

## 1. Architecture implemented

Emberline now has two deliberately separate catalogues:

- **Discovery:** `GET /api/v1/models/discover` and `GET /api/v1/models/discover/{model_id}` read public Hugging Face Hub metadata and Inference Providers metadata. They never call inference and never download weights.
- **Executable:** `GET /api/v1/models` remains the Phase 3 catalogue. It is built only from configured providers and validated hosted allowlists. Discovery does not add, remove or reorder any executable model.

The discovery service is `backend/app/services/model_hub.py`. The public routes are `backend/app/api/routes/model_hub.py`. `app/main.py` creates one `ModelHubService` in the lifespan, stores it on `app.state.hub`, and closes it on shutdown. Tests inject the same state.

The frontend page is `/models` (`frontend/app/models/page.tsx`, `frontend/components/hub/`). It is a client surface built on the existing ember design tokens, buttons, inputs, chips and typography. Navigation was added to the chat sidebar, Settings, Image Studio, the landing navigation and the landing footer.

No second provider registry, database migration or model selector change was introduced.

## 2. New backend endpoints

### `GET /api/v1/models/discover`

Parameters:

| Parameter | Behaviour |
| --- | --- |
| `q` | Hub `search`, 1–100 characters, pattern-validated |
| `task` | Valid pipeline tag, sent as `pipeline_tag` |
| `author` | Organisation or user, validated |
| `provider` | Known inference provider, sent as `inference_provider` |
| `library` | Known Hub library |
| `license` | Known-format licence id, sent as `filter=license:<id>` |
| `min_parameters`, `max_parameters` | Bounds in raw parameter counts; sent as Hub `num_parameters=min:…,max:…` |
| `sort` | `downloads`, `likes`, `trending`, `last_modified`, `created` |
| `limit` | Default 20, clamped to 50 |
| `cursor` | Opaque Hub cursor, 1–2048 safe characters |

Response: normalised `items`, `next_cursor`, `page_size`, `total` (always `null` because the Hub does not supply a total), `sort`, `filters`, `cached` and `cache_ttl_seconds`. No token, URL, upstream body or weight link is returned.

### `GET /api/v1/models/discover/{model_id}`

Accepts an `org/model` path, validates it against a strict pattern, and returns:

- normalised Hub metadata;
- bounded README text, stripped of HTML, scripts and styles;
- architectures from `config` and a limited repository file list;
- providers with status, context, output limit, pricing, supported parameters, tools and free-tier state when reported;
- repository URL;
- `executable` and an `activation` object with mode `hosted`, `allowlist_required`, `local_candidate`, `gated` or `unsupported`.

The detail endpoint never activates a model and never starts inference.

## 3. Discovery filters and pagination

Filters map to verified Hub parameters rather than invented ones: `search`, `pipeline_tag`, `author`, `inference_provider`, `library`, `filter=license:<id>` and `num_parameters=min:…,max:…`.

Sorting uses the Hub's camelCase values (`downloads`, `likes`, `trendingScore`, `lastModified`, `createdAt`) with `direction=-1`.

Pagination uses the upstream `Link: <…cursor=…>; rel="next"` header. Only the cursor value is retained; the next URL is never stored or followed, so a crafted cursor cannot redirect the backend. The client keeps a stack of cursors for Previous/Next and resets it whenever the query or a filter changes. Limit is bounded before the request, and the whole catalogue is never loaded into memory.

## 4. Compatibility classification

Each repository receives exactly one label:

| Label | Rule |
| --- | --- |
| `GATED` | Hub reports `gated` |
| `UNSUPPORTED` | Task has no execution path (embeddings, classification, audio, video, image generation outside the existing image adapter, and other listed tasks) |
| `HOSTED READY` | Non-gated chat task with a live provider mapping and a known licence |
| `LOCAL CANDIDATE` | Chat task, at most 4B parameters, transformers/ONNX library, known licence, not gated |
| `DISCOVERABLE` | Chat family but no hosted mapping and not a local candidate |
| `UNKNOWN` | Missing task or insufficient metadata |

The labels are metadata classifications, not runtime proof. `HOSTED READY` does not mean enabled; `LOCAL CANDIDATE` does not mean downloaded or tested. The existing Qwen browser model is untouched.

## 5. Hosted model validation

Hosted availability uses `https://router.huggingface.co/v1/models` as the authoritative live list. Detail loading also merges `inferenceProviderMapping` when a repository is absent from the router list. During implementation the router returned 104 models across 47 provider names.

Provider fields are copied only when present: status, provider model id, context length, maximum completion tokens, input/output pricing, supported parameters, tool support and free-tier flag. Missing values remain missing in the API and UI.

Enabling is separate from discovery. A `HOSTED READY` model remains non-executable unless it passes the existing `HostedModelCatalog` validation and is listed in `HF_HOSTED_ALLOWED_MODELS`, with `HF_HOSTED_ENABLED=true` and `HF_TOKEN` configured. The detail view explains that an operator must change server configuration. A frontend user cannot modify environment variables or inject a provider id.

## 6. Frontend features

- Hero search with 350 ms debounce, Enter to search immediately and a clear button.
- Filters for task, provider, library, licence, parameter size and sort; active-filter count and one-click clear.
- Discovery rails for trending, most downloaded, recently updated and featured hosted models.
- Paginated results below the rails, with page number, Previous/Next and preserved query/filters.
- Model cards showing name, publisher, repository id, task, downloads, likes, licence, parameter count when present, hosted provider count and compatibility label. Unknown values are shown as unknown, never invented.
- Detail panel with description, activation state, facts, provider comparison, context, pricing, supported parameters, architecture, files, revision and the original Hugging Face link.
- Saved-model collection with a count, local search, empty state and per-card toggle.
- Loading skeletons, empty results, retryable errors, disabled pagination edges and a cache indicator.
- Responsive grids and a full-width detail panel on small screens. Navigation links were added to the existing surfaces; the rest of the application design is unchanged.

## 7. Saved-model behaviour

Saved models use `localStorage` under `emberline.hub.saved.v1`, capped at 60 summaries. Each entry stores only display metadata, the compatibility label and the repository URL; the full list is not re-fetched. Saved entries can be removed, survive reloads on the same browser and are device-local like guest history.

Saving does not call the backend, create a database row, enable a provider, alter `HF_HOSTED_ALLOWED_MODELS` or add a model to the chat selector. Malformed storage is ignored safely.

## 8. Security controls

- Fixed outbound hosts: `huggingface.co` and `router.huggingface.co`. No user-supplied URL is fetched.
- Strict validation for model ids, authors, tasks, providers, libraries, licences, sorts, cursors, search text, limits and size bounds.
- Bounded upstream reads, an 8-second default timeout and one retry only for timeouts, transport errors and 502/503/504. `429` is not retried.
- Discovery rate limit kind `hub`, per user or hashed IP, default 30/minute, using the existing limiter.
- Token is read only from backend settings and sent only to the two official hosts. It is never returned, logged or included in errors. A test asserts this.
- Model-card content is stripped of scripts, styles and HTML before plain text is returned. Descriptions are rendered as text, never HTML.
- File names and config metadata are read; repository code is never executed and weights are never downloaded.
- Existing auth, guest mode, CORS, chat rate limits and provider allowlists are unchanged.
- `GET /api/v1/models` is independent of discovery. A Hub outage is isolated to the Hub page.
- In-process LRU cache (256 entries, 300-second default TTL) plus single-flight locking prevents duplicate upstream requests.

## 9. Exact test results

Backend, full suite (`cd backend && ./.venv/Scripts/python.exe -m pytest -o addopts="" -q`):

```text
240 passed, 1 skipped
```

The one skip is the pre-existing environment-dependent test, not a Hub test. `tests/test_model_hub.py` contains 46 passing tests covering search, every filter, sorting, size bounds, pagination, invalid ids/filters/cursors, detail, README sanitisation, missing metadata, gated and unknown-licence models, hosted mapping and router fallback, local classification, activation, caching, TTL expiry, timeouts, router failure, rate limits, token secrecy and catalogue isolation.

Frontend (`cd frontend && npm test`):

```text
Test Files  5 passed (5)
Tests       54 passed (54)
```

Hub tests cover formatting, query construction, detail path encoding, compatibility tones, saved storage including malformed data and the 60-item cap, cards, detail loading/error states, providers and activation messaging.

Also run, all passing:

```text
npm run lint
npm run typecheck
npm run build
```

`npm run build` prerendered `/models` as a static route. A live metadata smoke test against the public Hub succeeded (section 12). No live inference was called.

## 10. Files modified

New:

- `backend/app/services/model_hub.py`
- `backend/app/api/routes/model_hub.py`
- `backend/tests/test_model_hub.py`
- `frontend/app/models/page.tsx`
- `frontend/components/hub/ModelHub.tsx`
- `frontend/components/hub/ModelCard.tsx`
- `frontend/components/hub/ModelDetailPanel.tsx`
- `frontend/components/hub/CompatibilityBadge.tsx`
- `frontend/lib/hub.ts`
- `frontend/tests/hub.test.tsx`
- `EMBERLINE_PHASE_4_REPORT.md`

Modified:

- `backend/app/core/config.py` — Hub cache, timeout, rate-limit and README settings
- `backend/app/core/rate_limit.py` — `hub` limit kind
- `backend/app/main.py` — service lifespan and router inclusion
- `backend/tests/conftest.py` — test Hub service on `app.state`
- `backend/.env.example` — documented defaults
- `frontend/lib/api.ts` — discovery methods
- `frontend/app/globals.css` — Model Hub styles and responsive rules
- `frontend/components/chat/Sidebar.tsx`, `frontend/components/settings/SettingsPanel.tsx`, `frontend/components/image-studio/ImageStudio.tsx`, `frontend/components/landing/Landing.tsx` — Model Hub navigation
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROVIDER_CONFIGURATION.md`, `docs/DEPLOYMENT.md`, `docs/TESTING.md`

## 11. Remaining limitations

- The Hugging Face API does not expose a total repository count, so `total` is `null` and the UI reports per-page counts only. Counting the whole Hub would require crawling every page and is intentionally not done.
- The classifier is metadata-based. It does not prove that a hosted route works or that a browser-local model runs. Hosted activation still requires operator configuration and a real inference check.
- Local candidacy is a heuristic (chat task, ≤4B parameters, transformers/ONNX, known licence). It does not install, download, quantise or test a repository. No local activation path was added, and the existing Qwen model remains the only browser-local chat model.
- Saved models are local to one browser profile. They are not synced to an account and are not part of account export.
- The UI offers search plus task, provider, library, licence, size and sort filters. Author filtering exists in the API and through free-text search, but not as a dedicated form field.
- There is no side-by-side model-to-model comparison view. Provider comparison happens inside the detail panel.
- The discovery rails make four cached metadata requests on first load. That is bounded but not free.
- Hosted provider metadata can lag behind the actual router. A `live` status is not an inference verification.
- Live counts below are a sample of trending repositories, not the Hub catalogue.
- The page was inspected in the local preview at 440×900 and 1440×900. Search, filter reset, Next/Previous paging, the detail panel and saving were exercised with live metadata. Other widths and full accessibility auditing were not exhaustively checked, and there is no automated visual regression test.

## 12. Actual catalogue counts from real discovery

A read-only smoke test was run on 2026-12-14 against the public Hub through `ModelHubService` (no token, no inference, no downloads). It read five pages of 20 trending models with real cursors:

- Sampled repositories: 100 (100 unique; no duplicates across pages)
- `HOSTED READY`: 4
- `DISCOVERABLE`: 53
- `GATED`: 18
- `UNSUPPORTED`: 21
- `UNKNOWN`: 4
- `LOCAL CANDIDATE`: 0

The sample contained models such as `Qwen/Qwen4-35B-A3B`, GGUF conversions and `ideogram-ai/Ideogram-4.6-dev`, which explains the high gated/unsupported share. A separate detail read for `Qwen/Qwen3-4B-Instruct-2507` returned a 700-character sanitised description, 13 repository files, no live provider mapping and the label `DISCOVERABLE`.

A filtered query (`q=llama`, `task=text-generation`, `sort=likes`, `limit=5`) returned five real IDs led by `meta-llama/Llama-3.1-8B-Instruct` and a valid next cursor.

## 13. Counts separated by category

| Category | Count in this run |
| --- | --- |
| Discovered in the sample | 100 |
| Hosted-ready in the sample | 4 |
| Local candidates in the sample | 0 |
| Executable in this environment | 0 HF models (no allowlist configured) |

The executable catalogue is not derived from the sample. It depends on configured providers and the operator allowlist, and is served unchanged by `/api/v1/models`. The live smoke test did not configure a Hugging Face allowlist, so it did not make any discovered model executable. Phase 3 provider models remain governed by their own keys; their counts were not re-measured here.
