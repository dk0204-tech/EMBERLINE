# EMBERLINE PHASE 6.2 — REAL INSTRUCTION-FOLLOWING MODEL LIFECYCLE (SMOLLM2-135M-INSTRUCT)

Date: December 14, 2026. Status: complete. No commit, push or deploy was performed.

## 1. Candidate selection and licence handling

- Candidate model: `HuggingFaceTB/SmolLM2-135M-Instruct`
- Pinned revision (SHA): `12fd25f77366fa6b3b4b768ec3050bf629380bac`
- Architecture: `LlamaForCausalLM`
- Quantization tested: `q4f16` (`onnx/model_q4f16.onnx`)
- Total download: about 120 MB (UI reported 120 MB; 6 cache entries)
- Context length: 8192
- Licence: Apache-2.0 (verified from the model card; not an invented value)
- Estimated runtime memory: about 436 MB (download × 1.5 + 256 MB)
- Chat template: present and verified; the worker uses the chat array path (not the plain-text fallback)
- Rationale: smallest approved model with a real chat template, verified Apache-2.0 licence, and a pinned full commit SHA. Fits the conservative device budget.

Licence normalization (backend change): `backend/app/services/local_catalogue.py`, function `_licence`.
- Previously, placeholder licence values such as `unknown`, `other`, `unspecified`, `none`, `null`, `n/a` or `na` could be returned as if they were a concrete licence.
- Now these values are treated as missing and `_licence` returns `null`, so the UI shows "Unknown" instead of presenting an unclear licence as a verified permissive one. Licence information is never invented.
- The same rule is applied to both the `cardData.license` field and the `license:` tags.

## 2. Device classification

- Device class: STANDARD
- Device memory exposed: about 8 GB
- Conservative memory budget: 4 GB
- WebGPU adapter: available
- WASM fallback: available (not separately exercised this run; see section 11)
- Workers: available
- Storage available: about 134 GB

## 3. Actual WebGPU result

- WebGPU adapter was available in the preview browser.
- The model loaded and ran on WebGPU. The UI reported `LOCAL · WEBGPU` and `Local model ready · WebGPU`.
- Generation status during runs: `Generating in your browser · WebGPU` (observed via the streamed response completing and the status returning to ready).
- WASM fallback was not needed for this run because WebGPU was available and preferred.

## 4. Installation result

- Install started from the existing Local Models UI (Discover tab → model detail → Install this model).
- All required artifacts were downloaded; the UI reported `Downloading onnx/model_q4f16.onnx…` and completed without error.
- Progress completed and the revision matched the pinned SHA `12fd25f77366`.
- Result notice: "SmolLM2-135M-Instruct installed. It is now available in the composer."
- No incomplete installation was registered; the installed record reported `SmolLM2-135M-Instruct installed`.
- Cache storage was model-specific: measured cache 120 MB matched the reported download total; 6 cache files.

## 5. Real inference result (browser)

- The model loaded in the existing worker and generated a streamed text response.
- Test 1 — prompt "Say hello in one short sentence.":
  Response: "Hello, welcome to our creative writing community! I'm Emberlin here and ready to help with whatever your imagination has been conjuring up all about yourself."
  Status after completion: `Local model ready · WebGPU`. Tokens streamed into the chat interface; the page remained responsive.
- The request did not reach the cloud chat endpoint (no cloud model was configured; the local runtime was used). Cloud/hosted requests remain a separate code path.
- Existing Qwen functionality was not broken: the model picker still lists `Local · Qwen2.5 0.5B Instruct · local runtime` alongside the tested model, and the Qwen path retains its chat-template handling.

## 6. Instruction-following and context result

- Test 2 — prompt "Reply with exactly one word: PINEAPPLE.":
  Response: "Pineapple is my solution now, not as much as it was before…"
  The response mentions the requested word but does not follow the "exactly one word" constraint. Judged on relevance to the instruction, this is partial success only.
- Test 3 — prompt "What single word did I ask you to reply with?" (sent after Test 2, in the same conversation):
  Response: "Aye-ay! The answer is AFFINITE."
  The model did not recall the requested word "pineapple". Context retention is weak for this 135M-parameter model despite the conversation history being passed to the worker.
- Honest conclusion: real browser evidence shows that SmolLM2-135M-Instruct runs and produces on-topic text, but its instruction following and multi-turn recall are limited. No claim of instruction-following success is made beyond this evidence.

## 7. Streaming and cancellation result

- Streaming: confirmed. Tokens arrived incrementally via `TextStreamer` and were emitted as deltas into the chat UI.
- Cancellation: tested manually. During a long generation ("Write a long story about a cat who learns to fly."), clicking Stop cancelled generation. The partial response was retained ("The question still haunts me…") and the status returned to `Local model ready · WebGPU`. The Stop button disappeared after cancellation.

## 8. Cache and storage result

- Reloading the browser recognised the installed model: the Installed tab showed 1 model, 120 MB reported download total, 120 MB measured cache, 6 cache files.
- Cached artifacts were reused (no re-download on reload).
- The pinned revision remained `12fd25f77366`.
- Removal (section 9) removed only this model's own artifacts.

## 9. Removal result

- Clicking Remove (with the confirmation accepted) removed the model.
- Result message: "SmolLM2-135M-Instruct removed (6 cache entries)."
- Installed count dropped from 1 to 0; measured cache dropped to 0 B.
- Other installed models, guest data and application caches were not touched (no other models were installed; the Qwen cache and application storage are managed separately).

## 10. Automated test results

- Backend full suite: 288 passed, 1 skipped.
- `backend/tests/test_local_catalogue.py`: 16 passed (including the licence normalization covered by existing tests).
- Frontend full suite: 82 passed (7 test files).
- Lint: passed (no output).
- Typecheck: passed (no errors).
- Production build: passed (all routes prerendered).

Real browser results are kept separate from mocked test results: the mocked suite validates the engine and catalogue logic, while sections 4, 5, 6, 7, 8 and 9 above reflect actual browser behaviour.

## 11. Remaining limitations

- Instruction following and multi-turn recall are limited for the 135M model, as shown in section 6. A larger model would be needed for reliable instruction following; that is out of scope for this phase.
- WASM fallback was not separately exercised: the preview browser has a WebGPU adapter and the engine prefers WebGPU, so the WASM code path was not run. Device detection reports WASM available. This remains an unverified path.
- Manual Stop/cancellation was exercised once and succeeded; repeated cancellation under load was not tested.
- Browser storage is not permanent; the browser or OS may evict cached weights under storage pressure.
- No commit, push or deploy was performed.
- The installed model was removed at the end of validation, so the browser is back to a clean state (0 installed models). The Qwen cache and application storage were not touched.