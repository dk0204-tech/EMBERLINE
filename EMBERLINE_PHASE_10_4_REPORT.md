# EMBERLINE — Phase 10.4 Final Report
## Chat Intelligence, Answer Quality & Long-Context Reliability

Branch: `phase-10-multimodal-runtime` · HEAD before edits: `3f13167` (working tree clean) · No commit, push or deploy was made. Phase 11 was not started.

**Final verdict: COMPLETE** for the Phase 10.4 implementation and local verification. Live-provider execution and visual UI review remain deployment checks (see sections 14–15); no live model quality claim is made.

---

## 1. Confirmed root causes

1. **Context management was lossy and opaque.** `context.py` used fixed `ceil(chars / 4)`, ignored system/custom instructions, used a `max(2_000, ...)` floor that could exceed the actual window, and clipped an oversized newest message by keeping only its start and end. Clipping-only produced `truncated=false`. Metadata lacked the required token breakdown and modification state.
2. **Chat route used catalog output maxima as the completion budget.** It passed `info["max_output_tokens"]` (8,192) instead of a user-selected length profile, excluded system/custom instruction tokens from the budget, and could persist the clipped planned user message.
3. **Providers used one generic payload.** Groq sent fixed `temperature: 0.7` and deprecated `max_tokens: 8192` with no `reasoning_effort` or hidden reasoning format. Gemini sent temperature/top-p (ignored by Gemini 3.8 Flash) and fixed `maxOutputTokens: 8192` with no thinking configuration. Gemini also yielded thought parts if present.
4. **Finish reasons were discarded.** Groq, Gemini, xAI and Hugging Face did not forward `length`/`MAX_TOKENS`; SSE `done` carried no completion status, so a partial output looked complete. No provider-specific hidden reasoning control existed.
5. **Comprehensive document summary was naive retrieval.** A request to summarize a large document only retrieved top-k chunks and could claim a summary; there was no full-document coverage or staged map-reduce flow, and document context silently stopped at 12,000 characters with no coverage metadata.
6. **Local model silently lost input.** `buildLocalMessages` tail-sliced the current user message to fit 6,000 characters and silently dropped older messages without a warning. `dk_delta` limitations were understated in the selector/description.
7. **System prompt was generic.** It did not require preserving precise instructions, distinguishing facts from assumptions, reporting incomplete coverage or avoiding claims about omitted content.
8. **Frontend lacked quality controls and warnings.** No response mode/length, no context indicator, no output-truncated or local-limit warning, no incomplete badge, and task recommendations lacked data analysis/long-form tasks and explicit lightweight-local exclusions.
9. **Stale catalog output limits and incomplete task taxonomy.** Known profiles still listed 8,192 output tokens for all hosted models; model metadata carried no generation capabilities; backend/frontend taxonomies were missing explicit data-analysis and long-form-writing entries.

## 2. Incorrect or incomplete provider configurations (before → after)

| Provider / model | Before | After |
| --- | --- | --- |
| Groq `openai/gpt-oss-120b` | `temperature: 0.7`, `max_tokens: 8192`, no reasoning fields, finish ignored. Catalog output 8,192. | Context 131,072, model max output 65,536. `max_completion_tokens` from profile (1,024/4,096/8,192). Fast/Balanced/Deep → `reasoning_effort` low/medium/high (never `none`). **Corrected in Phase 10.4.1:** `include_reasoning: false`; `reasoning_format` is not sent because GPT-OSS does not support it. Finish reason captured. |
| Groq `qwen/qwen3.8-27b` | Same generic payload, finish ignored. Catalog output 8,192. | Context 131,072, model max output 16,384. Fast/Balanced/Deep → `reasoning_effort` none/medium/high (`high` lets Groq use its documented full mode). `reasoning_format: hidden`. `max_completion_tokens`. Finish reason captured. Vision capability retained; preview status retained. |
| Gemini `gemini-3.8-flash` | `temperature: 0.7`, `topP: 0.95`, `maxOutputTokens: 8192`, no thinking config, thought parts not filtered, finish ignored. Catalog output 8,192. | Context 1,048,576, model max output 65,536. No temperature/topP sent. `thinkingConfig: { thinkingLevel: LOW/MEDIUM/HIGH, includeThoughts: false }`. `maxOutputTokens` from profile. Thought parts filtered. `MAX_TOKENS` → `length`; safety/block filters → structured filtered error. |
| xAI | Fixed temperature and `max_tokens: 16_384`; only `content_filter` handled. | Resolved conservative profile, model-safe payload fields, finish callback for `length`/other. Existing API behavior and tests preserved. |
| Hugging Face hosted | Fixed settings payload and `finish_reason == content_filter` only. | Finish callback added; `stream_chat` interface compatible with existing `max_tokens` contract and tests. |
| Browser-local `dk_delta` | Approx. 4K context, 256 output, 6,000 chars, 12 messages; silently sliced newest message. | Limits unchanged and clearly disclosed. No reasoning cloud controls. Oversized current input is rejected before sending; older complete messages may be omitted with a warning; never switches to hosted. |

All four curated identities, provider mappings, manual model selection and local execution were preserved. Curated limits apply only when the configured underlying model id matches the documented model; a custom model id fails closed to conservative 32k context / 4k output and no reasoning controls.

## 3. Context management fixes

- New local deterministic estimator `conservative-unicode-v1` (no external token API, no uploads): ASCII word runs at 3 chars/token, punctuation/symbols at 0.75 tokens each, non-ASCII from UTF-8 bytes / 2, whitespace conservative, plus per-message role overhead. Checks cover code, JSON, Markdown, URLs, tables, numbers, symbols, non-Latin and mixed language.
- Budget account: actual model context window − reserved output − safety margin (model-window scaled, max 2,048) − provider/role overhead − system tokens − custom instruction tokens − document context tokens − image token estimate (Phase 10.4.1: 2,048 each for `dk_gamma`; 1,600 default for Gemini and unknown vision models; 0 for text-only models) − notice reserve. A request accepts at most three images.
- Latest user message is preserved whole if it fits. If not, the route returns structured `413 input_too_large` before any provider call, with an explanation and alternatives (shorter message, larger-context model, Document workspace). No clipping marker or hidden middle removal exists now.
- Older history is omitted only as complete user/assistant groups, in order, with a visible warning and accurate metadata.
- `ContextPlan.metadata` now includes original/final estimated input tokens, system/custom/document tokens, output reservation, context window, available input budget, safety margin, provider overhead, dropped historical messages, truncated message count, `current_user_input_modified: false`, omission reason, notice and estimator name.
- Boundary tests confirm an input exactly at the calculated limit is kept whole and one token beyond is rejected.

## 4. Long-input handling fixes

- Targeted document questions keep existing hybrid/lexical passage retrieval (`search_chunks`), page/source attribution and ownership checks.
- Comprehensive summary requests detect intent and load **all owned indexed chunks** in document order (`load_all_chunks`), never claiming top-k passages represent the whole file.
- If the full document fits the model input budget, all indexed sections are supplied whole with `full_document` coverage.
- Otherwise `run_staged_summary` packs every chunk into ordered batches, maps each batch with the selected model/profile, combines summaries (recursive reduce when needed), labels coverage, batch count and truncated section summaries, and returns all page references. Truncated section summaries mark coverage incomplete.
- Staged summaries are not persisted; raw uploaded content is not duplicated. Ownership is enforced in every query. Existing chunking, overlap, pages and ranking were not changed.
- Honest limitation: staged map calls run before SSE streaming starts, so users see a waiting request rather than incremental batch-progress events; coverage metadata/warnings arrive with the stream.

## 5. Model-specific reasoning configuration

- Central resolver: `backend/app/services/generation_profiles.py`.
- Response modes: `fast`, `balanced`, `deep`. Response lengths: `concise` (1,024), `standard` (4,096), `detailed` (8,192), always capped by the model's audited limit.
- Groq Qwen 3.8 27B: `none` / `medium` / `high`, hidden reasoning format. Qwen Fast uses non-thinking mode.
- Groq GPT-OSS 120B: `low` / `medium` / `high`; `none` is never sent.
- Gemini 3.8 Flash: `LOW` / `MEDIUM` / `HIGH` thinking levels, `includeThoughts: false`, no unsupported sampling fields.
- xAI/HF and unknown models: conservative profile, Balanced mode only unless model metadata declares otherwise, output capped by catalog max, no invented reasoning controls.
- Hidden reasoning is never returned to the UI: Groq hides reasoning at the API, Gemini filters thought parts, and provider deltas carry only answer content.

## 6. Output token corrections

- Audited catalog maxima updated: Gemini 3.8 Flash 65,536 output / 1,048,576 context; GPT-OSS 120B 65,536 output / 131,072 context; Qwen 3.8 27B 16,384 output / 131,072 context; local `dk_delta` 256 output / 4,096 context.
- Safe defaults (not provider maxima) come from selected response length and are reserved before allocating input context.
- Groq uses `max_completion_tokens` instead of deprecated `max_tokens`. Gemini uses `maxOutputTokens`. HF retains its existing `max_tokens` setting contract; xAI uses its conservative profile field.
- `GET /api/v1/models` now exposes a secret-free `generation` capability object per model including modes, lengths, per-length token budgets, reasoning support, limits and limitations.

## 7. System prompt changes

`DEFAULT_SYSTEM_PROMPT` now instructs the model to answer the actual question, preserve important user details, follow format/language, keep precise technical details and examples instead of generic replacement, distinguish facts from assumptions, state uncertainty, never invent citations/statistics/actions, use supplied document material, cite `[filename, page N]`, not claim full-document coverage when only passages/partial sections were supplied, state when content was omitted or coverage is incomplete, and not expose hidden reasoning traces.

## 8. Document processing improvements

- Full-document coverage versus retrieved-passage coverage versus general model knowledge is distinguished in `retrieval`, `document_coverage` and SSE warnings.
- Multi-document staged summaries preserve source filenames/pages and document order; section markers in tests verify every chunk entered the map stage.
- Truncated map/reduce output is reported as incomplete coverage, not silently accepted.
- Existing document upload, OCR/chunking, hybrid search and ownership architecture were reused; no database migration was added.

## 9. Frontend controls and warnings

- Composer exposes **Mode** (Fast/Balanced/Deep) and **Length** (Concise/Standard/Detailed) only when supported by the selected model. Settings persist in `useSettings`.
- Context indicator shows conservative **estimated input** usage, actual context limit, available response budget and room left. It is labelled as an estimate, not a provider-reported count.
- Visible model information shows current identity, provider, configured underlying model, context and max output; local model shows an explicit lightweight warning.
- Warnings cover omitted history, oversized input, incomplete/truncated document coverage, output-length truncation, incompatible task/modality and local model limits.
- Truncated answers get an `Incomplete` badge and message; cancellation gets `Stopped`; SSE `done` carries `finish_reason`, `completion_status`, `incomplete`, `output_truncated`, `response_mode`, `response_length`.
- `dk_delta` clearly shows lightweight 0.5B limits (~4K context, 256 output, 6,000 input chars, 12 messages), blocks oversized current input with an alert, warns when older messages are omitted, never slices current content and never calls a hosted endpoint.
- Task-aware recommendations add Data analysis and Long-form writing, treat context/output/reasoning/document compatibility as hard filters, exclude lightweight `dk_delta` from complex reasoning/long output/document tasks with an explanation, and keep manual selection authoritative. Recommendations are not quality benchmarks.

## 10. Evaluation harness

- Dataset: `backend/evaluations/chat_models_v1.jsonl` (`chat-eval-v1`, 12 synthetic curated cases across factual, multi-step reasoning, long-context extraction, long-document summary, code, instructions, data interpretation, technical explanation, multilingual and insufficient-information honesty). Each case records input, expected answer, verification criteria/terms/method, required evidence, task category and difficulty.
- Offline mode validates dataset, context planning, profiles/payloads and routing with no network.
- Mocked mode uses `httpx.MockTransport` to validate provider SSE parsing and finish metadata; it never claims answer accuracy.
- Optional live command `backend/scripts/evaluate_chat_models.py --mode live` requires `--confirm-live`, warns about charges, skips unconfigured providers, skips browser-local `dk_delta` in the CLI, stores model/profile/request metadata and response checks but no API secrets or input prompts, and never runs automatically or in CI.
- `EMBERLINE_PHASE_10_4_EVALUATION.md` records the actual offline/mocked outcomes. Live evaluation was **not** run.

## 11. Modified files

- `backend/app/api/routes/chat.py`
- `backend/app/providers/base.py`
- `backend/app/providers/gemini.py`
- `backend/app/providers/groq.py`
- `backend/app/providers/huggingface.py`
- `backend/app/providers/router.py`
- `backend/app/providers/xai.py`
- `backend/app/schemas/chat.py`
- `backend/app/services/chat.py`
- `backend/app/services/context.py`
- `backend/app/services/model_identity.py`
- `backend/app/services/task_classification.py`
- `backend/tests/test_context.py` (old clipping assertion replaced with the new explicit rejection contract)
- `frontend/components/chat/ChatMessage.tsx`
- `frontend/components/chat/ChatWorkspace.tsx`
- `frontend/components/chat/Composer.tsx`
- `frontend/hooks/useChat.ts`
- `frontend/hooks/useSettings.tsx`
- `frontend/lib/api.ts`
- `frontend/lib/local-inference/model-config.ts`
- `frontend/lib/orchestration.ts`
- `frontend/lib/types.ts`
- `docs/ARCHITECTURE.md`
- `docs/PROVIDER_CONFIGURATION.md`
- `docs/TESTING.md`

## 12. Created files

- `backend/app/services/generation_profiles.py`
- `backend/app/services/long_document.py`
- `backend/app/services/chat_evaluation.py`
- `backend/evaluations/chat_models_v1.jsonl`
- `backend/scripts/evaluate_chat_models.py`
- `backend/tests/test_phase10_4.py`
- `backend/tests/test_chat_evaluation.py`
- `backend/tests/test_phase_10_4_task_eval.py`
- `frontend/lib/context-budget.ts`
- `frontend/tests/phase10_4.test.ts`
- `EMBERLINE_PHASE_10_4_EVALUATION.md`
- `EMBERLINE_PHASE_10_4_REPORT.md`

## 13. Test results (exact)

Backend final:
- `cd backend && python -m pytest -q` → exit 0.
- Exact counts with `cd backend && python -m pytest -o addopts="" -q` → **448 passed, 15 skipped, 1 warning in 17.26s**.
- Baseline Phase 10: 418 passed, 15 skipped. Phase 10.4 added 30 passing tests; same skips: 1 Tesseract missing, 6 PostgreSQL audio (`TEST_DATABASE_URL` unset), 6 PostgreSQL JSONB (`TEST_DATABASE_URL` unset), 2 PostgreSQL vector (isolated binaries unavailable).
- Focused backend run (`test_phase10_4.py`, `test_chat_evaluation.py`, `test_phase_10_4_task_eval.py`, `test_context.py`, `test_chat_stream.py`, `test_provider_regression.py`, `test_huggingface.py`, `test_xai.py`) → **98 passed in 0.86s**.
- Warning: upstream `fitz` FutureWarning recommending `pymupdf` in `test_ocr.py`.

Frontend final:
- `cd frontend && npx vitest run` → **12 files passed, 148 tests passed** (baseline 11 files / 136 tests; +12 tests).
- `npm run lint` → exit 0.
- `npm run typecheck` → exit 0.
- `npm run build` → exit 0; Next.js production build compiled and generated 11 static pages.
- Focused frontend tests (`phase10_4.test.ts`, `local-inference.test.ts`) → **2 files, 40 tests passed**.
- Non-failing Node notice about experimental localStorage flag.

Evaluation scripts:
- Offline mode → exit 0, 12 cases, four model checks.
- Mocked mode → exit 0: `dk_alpha`, `dk_beta`, `dk_gamma` `mock_transport_ok`; `dk_delta` `not_executed_browser_local`.
- Live mode without `--confirm-live` → exit 2, no requests made. No live provider evaluation was run.

No mock result is reported as actual model quality verification. Existing tests were preserved except the single obsolete assertion that required the forbidden newest-message clipping behavior, which was replaced with a stricter rejection test.

## 14. Known limitations

- **No live provider calls** were made. Real Gemini/Groq acceptance of the exact reasoning payloads and finish behavior is not yet observed; mocks only prove request construction and parsing.
- **No exact provider tokenizer.** The conservative local estimator may overestimate and reject near-limit inputs earlier than a provider would; this is deliberate and avoids external token-count uploads. Exact token counts are provider-side only and are not fabricated in the UI.
- **Staged summarization** uses sequential map/reduce calls within the user's request (extra provider usage, no paid fallback). Progress is reported via coverage metadata/warning after preparation; there are no incremental batch progress events yet. A truncated map summary is labelled incomplete coverage.
- **Incomplete remote persistence:** no database migration was added. Incomplete/cancelled answers saved for signed-in users include an explicit bracketed incomplete marker in stored text; the rich `Incomplete`/`Stopped` badge is preserved for the live/guest conversation, not in the remote message schema.
- **`dk_delta` remains a 0.5B local model** with its fixed limits; it was not upgraded or presented as hosted-class. Its browser runtime was not exercised with real weights in automated tests.
- **Frontend UI was not visually inspected** in a browser; only tests, lint, typecheck and production build were run. Light/dark/mobile visual review is still needed.
- **Recommendations and evaluation checks are heuristics**, not measured intelligence or full semantic grading. Offline/mocked runs do not verify answer accuracy.

## 15. Remaining live-provider verification requirements

1. Deploy or run with real keys and confirm `GET /api/v1/models` exposes the expected `generation` objects and limits.
2. Send real requests for `dk_alpha` in Fast/Balanced/Deep and Concise/Standard/Detailed; confirm Gemini accepts `thinkingConfig.thinkingLevel` with no temperature/topP errors, thought traces never appear, and `MAX_TOKENS` becomes an incomplete warning.
3. Send real requests for `dk_beta` and `dk_gamma`; confirm Groq accepts `max_completion_tokens`, `reasoning_effort` (`none` only on Qwen Fast, low/medium/high on GPT-OSS), GPT-OSS `include_reasoning: false` with no `reasoning_format`, and Qwen `reasoning_format: hidden` with no `include_reasoning`; force a length cutoff and confirm the UI labels it incomplete.
4. Verify `dk_gamma` vision still works and `dk_beta` remains text-only.
5. In a real browser, check `dk_delta` local inference: normal prompts run locally, oversized input is blocked with the 4K/256/6,000/12 warning, older history omission warns, no network call to `/api/v1/chat/stream` and no automatic hosted switch.
6. Upload a large owned document and request a comprehensive summary; confirm staged coverage/warnings, page references, no claim of full coverage when truncated, and that another user's document cannot be read.
7. Run the manual live evaluation command with selected models/cases after accepting possible charges, review outputs manually, and keep the report free of keys/input prompts.
8. Visually check composer controls, context estimate, warnings, model metadata and incomplete/stopped states on desktop and mobile.

## 16. Ready to commit?

**Yes — ready to commit after your review**, with the limitations above. Nothing was committed, pushed or deployed. The working tree contains Phase 10.4 changes only; no Phase 11 work was started.
