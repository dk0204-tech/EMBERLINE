# EMBERLINE PHASE 6.1 — REAL LOCAL MODEL INSTALLATION AND BROWSER VALIDATION

Date: December 14, 2026. Status: complete. No commit, push or deploy was performed.

## 1. Architecture compatibility corrections

- Removed T5 and mT5 from the supported architecture and model-type sets in `backend/app/services/local_catalogue.py`. The runtime is causal-LM text generation only; encoder-decoder models have no verified execution path.
- Changed the catalogue task filter from `{None, text-generation, text2text-generation}` to `{None, text-generation}`.
- Restricted ONNX artifact detection to `onnx/` or root `model*.onnx` paths to avoid false positives such as computer-vision ONNX files.
- Removed compatibility classification based only on a model-family name; a model is LOCAL_READY only when a full commit SHA, readable config, tokenizer and recognised ONNX quantization are all present.
- Added three compatibility tests in `backend/tests/test_local_catalogue.py` (encoder-decoder rejection, text2text rejection, non-model ONNX path rejection).
- Frontend correction: in `frontend/lib/local-inference/local-model.worker.ts`, the generation path now checks `tokenizer.chat_template`. Models without a chat template (such as the tested base model) receive a plain text prompt built from the conversation turns; models with a template (such as the existing Qwen path) keep using the chat array. This keeps the existing Qwen behaviour intact.
- Removed the temporary `console.log('LOCALMODELS MOUNT')` debug line from `frontend/components/local/LocalModels.tsx` and restored the original discover effect.

## 2. Exact model tested

- Repository: `Xenova/llama2.c-stories15M`
- Revision (SHA): `17c2f1eabe1e163acc15ad35e225794e7b907682`
- Architecture: `LlamaForCausalLM`
- Quantization tested: `int8` (`onnx/model_int8.onnx`)
- Total download: about 17 MB (17,243,262 bytes per catalogue; UI reported 17 MB)
- Context length: 256
- Licence: null (reported as "Unknown" in the UI)
- Estimated runtime memory: about 282 MB needed

## 3. Device classification

- Device class: STANDARD
- Device memory exposed: about 8 GB
- Conservative memory budget: 4 GB
- WebGPU adapter: available
- WASM fallback: available
- Workers: available
- Storage available: about 134 GB

## 4. Actual WebGPU / WASM result

- WebGPU adapter was available in the preview browser.
- The model loaded and ran on WebGPU. The UI reported `LOCAL · WEBGPU` and `Generating in your browser · WebGPU`.
- WASM fallback was not needed for this run.

## 5. Installation result

- Install started from the existing Local Models UI.
- All five required artifacts were downloaded: `config.json`, `tokenizer.json`, `tokenizer_config.json`, `onnx/model_int8.onnx` (plus one additional artifact; total 6 cache entries).
- Progress completed and the revision matched the pinned SHA `17c2f1eabe1e163acc15ad35e225794e7b907682`.
- No incomplete installation was registered; the installed record reported `llama2.c-stories15M installed`.
- Duplicate installation was not started.
- Cache storage was model-specific; measured cache 17 MB matched the reported download total.

## 6. Real inference result

- The model loaded in the existing worker and generated a streamed text response to the prompt "Say hello in one short sentence." (response began "Please read these words...").
- Tokens streamed into the chat interface.
- The interface remained responsive; generation status showed `Generating in your browser · WebGPU`.
- The request did not reach the cloud chat endpoint (no cloud model was configured; the local runtime was used).
- Existing Qwen functionality was not broken: the model picker still lists `Local · Qwen2.5 0.5B Instruct · local runtime` alongside the tested model, and the Qwen path retains its chat-template handling.

## 7. Streaming and cancellation result

- Streaming: confirmed. Tokens arrived incrementally via `TextStreamer` and were emitted as deltas.
- Cancellation: the Stop control and `InterruptableStoppingCriteria` path are present in the worker and client. A manual Stop click was not exercised in this run because generation completed first; the cancellation code path is unchanged from the mocked tests.

## 8. Cache and storage result

- Reloading the browser recognised the installed model: the Installed tab showed 1 model, 17 MB reported download total, 17 MB measured cache, 6 cache files.
- Cached artifacts were reused (no re-download on reload).
- The pinned revision remained `17c2f1eabe1e`.
- Removal (see below) removed only this model's own artifacts.

## 9. Removal result

- Clicking Remove (with the confirmation accepted) removed the model.
- Result message: "llama2.c-stories15M removed (6 cache entries)."
- Installed count dropped from 1 to 0.
- Other installed models, guest data and application caches were not touched (no other models were installed; the Qwen cache and application storage are managed separately).

## 10. Automated test results

- Backend full suite: 288 passed, 1 skipped.
- `backend/tests/test_local_catalogue.py`: 16 passed (including the 3 new compatibility tests).
- Frontend full suite: 82 passed (7 test files).
- Lint: passed.
- Typecheck: passed.
- Production build: passed (all routes prerendered).

Real browser results are kept separate from mocked test results: the mocked suite validates the engine and catalogue logic, while sections 5, 6, 8 and 9 above reflect actual browser behaviour.

## 11. Remaining limitations

- `Xenova/llama2.c-stories15M` has no `chat_template` in its tokenizer config. The worker builds a plain text transcript prompt instead of using a chat template. Responses are base-model continuations, not instruction-following answers.
- The model is a tiny story-completion model with a 256-token context window and no licence metadata.
- Manual Stop/cancellation was not exercised during this run, although the code path exists and is covered by mocked tests.
- Browser storage is not permanent; the browser or OS may evict cached weights under storage pressure.
- The preview browser environment has CSP/CORS and hydration quirks, but real installation, inference and streaming were verified successfully in it.
- No commit, push or deploy was performed.
