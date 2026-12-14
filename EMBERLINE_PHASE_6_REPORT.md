# Emberline Phase 6 — Local model manager and browser inference expansion

Date: 2026-12-14. Branch: `main`. Base commit: `3c0622f` (`Add model lifecycle and inference verification`). Phase 6 changes are uncommitted, as requested.

No model weights were downloaded. No paid inference request was made. No provider key was configured or changed. No database migration was added. No commit, push or deploy was performed. All existing Phase 3–5 functionality is preserved, including the browser-local Qwen path.

## 1. Implementation details

Phase 6 adds a metadata-only browser-local ONNX model catalogue, a client-side hardware assessment, a pinned-revision install flow, an install worker, a storage manager and a unified local inference path that reuses the existing Transformers.js worker. It keeps local chat requests out of the cloud backend.

Backend:

- `backend/app/services/local_catalogue.py` **(new)** implements `LocalModelCatalogue`. It reads only public Hugging Face metadata and repository file trees. It never downloads weights, runs remote code or starts inference. A model is installable only when it has a full 40-character commit SHA, a readable `config.json`, a tokenizer, a supported causal-LM architecture or model type, a text-generation task and a recognised ONNX quantization with a runtime dtype. Custom code disqualifies a model.
- `backend/app/api/routes/local_models.py` **(new)** exposes `GET /api/v1/local-models` and `GET /api/v1/local-models/{model_id}`. Inputs are validated and rate-limited with the existing `hub` bucket. Outbound hosts are fixed to `huggingface.co`.
- `backend/app/main.py` registers the router and creates `app.state.local_catalogue` in lifespan, closing it on shutdown.
- `backend/tests/conftest.py` creates the catalogue with the test settings.

Frontend:

- `frontend/lib/local-inference/device.ts` **(new)** detects WebGPU by requesting a real adapter, detects WASM and Worker support, reads approximate device memory and storage quota, classifies the device and estimates required memory.
- `frontend/lib/local-inference/inventory.ts` **(new)** persists installed model records in `localStorage`, tracks last-used timestamps, detects unregistered cached artifacts and validates pinned revisions.
- `frontend/lib/local-inference/installer.ts` **(new)** verifies the revision before and after download, runs the install worker, reports progress, supports cancellation and refuses a changed revision.
- `frontend/lib/local-inference/install.worker.ts` **(new)** performs the browser-side download and cache work for one quantization.
- `frontend/lib/local-models.ts` **(new)** holds types, formatting, filters, runtime quantization support, best-quantization selection and spec building.
- `frontend/lib/local-inference/types.ts`, `engine.ts`, `local-model-client.ts`, `local-model.worker.ts` and `model-config.ts` were extended so an installed model with a pinned revision can be loaded, streamed, cancelled and disposed. The existing Qwen path remains intact.
- `frontend/lib/api.ts` adds `localModels` and `localModel` calls.
- `frontend/components/local/LocalModels.tsx` and `LocalModelCard.tsx` **(new)** implement the Local Models page: hardware panel, discovery, filters, sort, model cards, detail panel, install progress, installed-model management, cache scan, update check and storage totals.
- `frontend/app/models/local/page.tsx` **(new)** exposes the page at `/models/local`.
- `frontend/components/hub/ModelHub.tsx` links to the Local Models page.
- `frontend/components/chat/ChatWorkspace.tsx` and `frontend/hooks/useChat.ts` keep local chat routing separate from cloud routing and restore the selected local model.
- `frontend/app/globals.css` adds the Local Models styles.

## 2. Catalogue and compatibility

Discovery uses the Hugging Face search API with `filter=onnx` and `pipeline_tag=text-generation`, then inspects each repository in depth. Classification order:

1. Gated repository → `GATED`.
2. Missing immutable 40-character SHA → `UNKNOWN`.
3. Unreadable file tree → `UNKNOWN`.
4. Custom Python code or `auto_map` → `UNSUPPORTED`.
5. Architecture or model type not in the verified set → `LOCAL_CANDIDATE`.
6. Non-text-generation task → `UNSUPPORTED`.
7. Missing `config.json` → `LOCAL_CANDIDATE`.
8. Missing tokenizer files → `LOCAL_CANDIDATE`.
9. No ONNX file with a recognised quantization → `LOCAL_CANDIDATE`.
10. Missing runtime dtype → `LOCAL_COMPATIBLE`.
11. Repository does not declare the Transformers.js runtime tag → `LOCAL_COMPATIBLE`.
12. All checks pass → `LOCAL_READY`, installable.

Only `LOCAL_READY` models are offered for installation. Parameter count is never used as the compatibility rule. The supported set covers 26 causal-LM architectures and 27 model types, including Llama, Qwen 2/3, Mistral, Mixtral, Gemma, Phi, GPT-2/Neo/J, OPT, Bloom, Falcon, StableLM, OLMo, SmolLM, Granite, Cohere, Exaone, InternLM2, MiniCPM, T5 and mT5. Ten quantization names are recognised: `q4f16`, `q4f32`, `q4`, `q8`, `int8`, `uint8`, `fp16`, `fp32`, `bnb4`, `int4`.

## 3. Hardware assessment

The client assesses:

- WebGPU: `navigator.gpu.requestAdapter()` must return a real adapter. Exposing `navigator.gpu` alone is not enough.
- WASM availability.
- Worker availability.
- Approximate device memory from `navigator.deviceMemory` when exposed.
- Hardware concurrency.
- Storage quota and usage from `navigator.storage.estimate()` when supported.
- Existing cached model files.
- Estimated download size.
- Estimated runtime memory.

Device classes:

- `LOW RESOURCE`
- `STANDARD`
- `HIGH RESOURCE`
- `UNKNOWN`

Memory is estimated as download size plus roughly 25% overhead and tokenizer/config overhead, with a safety factor. The assessment is approximate, stays on the device and is never sent to the backend. A WASM fallback is used for quantizations that do not require WebGPU. A model is not installable on the current device when the estimate exceeds the conservative budget or when storage is insufficient.

## 4. Revision pinning

Every installed model records:

- Repository ID.
- Exact 40-character revision SHA.
- Quantization name.
- Runtime format.
- Required files.
- Artifact paths and sizes.
- Compatibility state.
- Installation timestamp.
- Last-used timestamp.
- Last device.

Downloads use `https://huggingface.co/{repo}/resolve/{revision}/{path}` with the pinned SHA. Mutable `main` references are never used. The installer verifies the revision in the detail response before starting and again after the worker finishes. If the revision changed, installation stops and no record is saved. Custom repository code is never executed.

## 5. Local Models UI

The page at `/models/local` includes:

- A hardware panel with WebGPU, WASM, workers, memory signal, conservative budget and storage.
- Search, architecture filter, quantization filter, size filter, compatibility filter, fit filter and sort.
- Model cards with name, publisher, repository ID, architecture, quantization, download size, context capacity, revision, compatibility and estimated requirements.
- A detail panel with description, architecture, ONNX artifacts, quantizations, revision, download requirements, runtime, hardware compatibility, limitations and the repository link.
- An installed-models tab with size, revision, quantization, cache usage, last-used time, runtime compatibility and update availability.
- Removal of individual models and clearing of model-specific cache.
- Detection of cached but unregistered artifacts.
- Detection of installed models whose pinned revision no longer matches.

Metadata is never fabricated; missing values are shown as unknown.

## 6. Download and installation engine

Downloads are explicitly user-initiated. The engine:

- Never downloads during discovery or detail viewing.
- Shows the estimated size before installation.
- Reports real progress where available.
- Supports cancellation.
- Handles network, storage and corruption failures through the worker.
- Avoids duplicate concurrent downloads through the install state.
- Does not silently retry with another quantization or revision.
- Verifies revision consistency before and after.
- Cleans up incomplete artifacts safely.

Browser storage and the Transformers.js cache are used. The browser or operating system may evict cached data; the UI states this.

## 7. Unified browser inference engine

The existing worker system was extended to:

- Load an installed model by pinned revision.
- Select WebGPU or WASM from actual compatibility.
- Stream tokens.
- Support cancellation.
- Support configurable generation parameters within model limits.
- Handle loading and inference errors.
- Dispose of unused pipelines.
- Avoid loading several large models into memory at once.
- Preserve the Qwen execution path.
- Keep local chat requests out of the cloud backend.

Only text generation is supported. Image, audio and video tasks are not claimed.

## 8. Model selection and chat integration

The composer keeps cloud, hosted Hugging Face and browser-local models separate. Only installed and compatible local models are selectable as runnable local models. An uninstalled candidate is never shown as ready. Switching models disposes of the previous local pipeline when needed, preserves the conversation, restores the selected model and shows the execution mode. Local messages are not sent to Gemini, Groq, xAI or Hugging Face hosted inference.

## 9. Storage management

The manager displays:

- Total installed model storage.
- Per-model storage.
- Cached artifacts.
- Incomplete downloads.
- Available browser quota where supported.

It supports removing individual models, clearing model-specific cache, detecting unregistered cached artifacts and detecting revision mismatches. It does not delete files belonging to other application features. Browser storage is not claimed to be permanent.

## 10. Testing

Backend tests: 285 passed, 1 skipped. New file `backend/tests/test_local_catalogue.py` covers ready models, pinned revisions, sizes, custom code rejection, `auto_map`, missing tokenizer, missing ONNX, short revision, gated models, unverified architecture, unknown quantization, filters and size sort, invalid input and fixed host usage.

Frontend tests: 82 passed across 7 files, including `tests/local-models.test.ts` (20 tests) for WebGPU detection, WASM fallback, device classification, compatibility assessment, revision pinning, installation state, progress, cancellation, insufficient storage, cache management, worker disposal and multi-model memory protections, plus the existing `tests/local-inference.test.ts` (28 tests) for Qwen regression and routing.

Also passing:

```text
npm run lint
npm run typecheck
npm run build
```

No automated test downloads model weights. No paid inference request was made.

## 11. Known limitations

- No live model was downloaded or run in this environment. Compatibility is based on repository metadata and the verified architecture set.
- Browser storage may be evicted by the browser or operating system.
- WebGPU availability and memory estimates are approximate and browser-dependent.
- Only text generation is supported locally.
- Update detection compares the pinned revision with the current Hub revision; it does not download automatically.
- The inventory is stored in browser `localStorage`; it is not synced across devices or accounts.
- The first install requires network access to Hugging Face.
- Some recognised quantizations require WebGPU and are not offered on WASM-only devices.

## 12. Exact files modified

New:

- `backend/app/services/local_catalogue.py`
- `backend/app/api/routes/local_models.py`
- `backend/tests/test_local_catalogue.py`
- `frontend/lib/local-inference/device.ts`
- `frontend/lib/local-inference/install.worker.ts`
- `frontend/lib/local-inference/installer.ts`
- `frontend/lib/local-inference/inventory.ts`
- `frontend/lib/local-models.ts`
- `frontend/app/models/local/page.tsx`
- `frontend/components/local/LocalModelCard.tsx`
- `frontend/components/local/LocalModels.tsx`
- `frontend/tests/local-models.test.ts`
- `EMBERLINE_PHASE_6_REPORT.md`

Modified:

- `backend/app/main.py`
- `backend/tests/conftest.py`
- `frontend/lib/api.ts`
- `frontend/lib/local-inference/types.ts`
- `frontend/lib/local-inference/engine.ts`
- `frontend/lib/local-inference/local-model-client.ts`
- `frontend/lib/local-inference/local-model.worker.ts`
- `frontend/lib/local-inference/model-config.ts`
- `frontend/hooks/useChat.ts`
- `frontend/components/chat/ChatWorkspace.tsx`
- `frontend/components/hub/ModelHub.tsx`
- `frontend/app/globals.css`
- `frontend/tests/local-inference.test.ts`
- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/PROVIDER_CONFIGURATION.md`
- `docs/DEPLOYMENT.md`
- `docs/TESTING.md`
- `docs/screenshots/phase6-local.png` (preview capture)

No commit, push or deploy was performed.
