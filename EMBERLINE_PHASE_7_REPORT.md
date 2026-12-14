# EMBERLINE PHASE 7 — INTELLIGENT MODEL ORCHESTRATION REPORT

## 1. Architecture

The orchestration layer is **client-side only** because local model availability and device capabilities are browser-specific; backend services are retained as deterministic logic reusing existing catalogue/status metadata as source of truth. One orchestration layer consumes the existing executable model catalogue (`api.models()`) and the installed local inventory (`LocalModelCatalogue`). It introduces no second registry and no provider calls: recommendations are computed purely from metadata already on the client.

**Supported execution providers:**
- Gemini
- Groq text
- Groq vision
- xAI
- Hugging Face hosted models
- Browser-local Qwen and other installed local models
- Cloudflare Image Studio (as a separate image capability, not a chat LLM)

**Failure mode:** A failure in the orchestration layer **never** breaks ordinary manual model selection. Callers treat every result as advice unless the user has explicitly enabled automatic selection.

**Hard compatibility filters** run first (vision required for image tasks, local-only excludes hosted, sufficient context, installed runtime-ready local, unavailable excluded, unsupported tool calling not advertised). After filtering, transparent configurable weights score candidates.

## 2. Model Capability Profile Structure

| Field | Type | Description |
|---|---|---|
| `public_model_id` | `str` | Unique model identifier (never infer quality from name) |
| `provider` | `str` | Cloud provider name |
| `execution` | `ExecutionKind` (`hosted` \| `local` \| `image`) | Where the model runs |
| `verification` | `VerificationState` (`provider-verified` \| `runtime-verified` \| `declared` \| `unknown`) | Three evidence categories only |
| `vision` | `bool` | Supports image input |
| `streaming` | `bool` | Streaming supported |
| `contextLimit` | `int \| null` | Verified context window size |
| `maxOutputTokens` | `int \| null` | Maximum output length |
| `freeTier` | `bool` | Provider declares free tier |
| `cost` | `CostEvidence` | `{ perToken: number \| null, refreshedAt: number \| null }` |
| `unavailable` | `bool` | Flagged unavailable by lifecycle |
| `localReadiness` | `LocalReadiness` (`installable-candidate` \| `installed` \| `runtime-ready` \| `loaded`) | Installed/runtime state |
| `localInstallId` | `str \| null` | Install record id |
| `quantizations` | `string[]` | Quantization formats |
| `restrictions` | `string[]` | Known restrictions from status |

**Verification mapping from existing status fields:**
- `INFERENCE_VERIFIED` / `inference_verified` → **runtime-verified** (engine-tested)
- `MODEL_VERIFIED` / `verification_status === 'verified'` → **provider-verified**
- `CONFIGURED_UNVERIFIED` / `verification_status === 'unverified'` / `LOCAL_READY` / `verification_status === 'installed'` → **declared**
- Local models without explicit status → **declared** (pinned runtime only)
- Unknown → remains **unknown**

## 3. Task Taxonomy

### General tasks
- General conversation / Q&A / Creative writing / Explanation

### Technical tasks
- Code generation / Code debugging / Code explanation / Software architecture / Technical documentation

### Reasoning tasks
- Mathematics / Logical reasoning / Analytical problem-solving / Multi-step reasoning

### Knowledge tasks
- Summarisation / Long-document analysis / Information extraction / Research assistance

### Multimodal tasks
- Image understanding / Image generation (only where an execution engine exists)

### Execution preferences
- Fast response / Local-only / Privacy-first / Hosted inference / Long-context processing

**Explicit task selection is the primary source of intent.** Lightweight, transparent keyword heuristics may offer suggestions but never send the user's prompt to an additional AI model for classification. Users may correct the suggested task before execution.

## 4. Recommendation Scoring

Deterministic scoring with **hard compatibility filters first**, then configurable weighted factors:

1. **Task capability** (0.25): vision support for vision tasks; otherwise neutral
2. **Verification** (0.20): provider-verified > runtime-verified > declared > unknown
3. **Context suitability** (0.15): known context vs. needed context; unknown stays neutral
4. **Execution mode** (0.15): matches user preference; hosted gets neutral penalty for local preference
5. **Hardware compatibility** (0.10): runtime-ready quantizations + WebGPU/WASM evidence
6. **Cost** (0.10): known pricing metadata; local = zero cost (fact, not invented price)
7. **Speed evidence** (0.05): measured tokens/sec from local benchmarks; unknown is neutral

**Weights are fully transparent and configurable** per deployment. Unknown capability never receives a fabricated positive score.

**Returned result includes:** recommended model, alternative models (≤3, executable only), suitability score (0–1, heuristic), execution mode, reasoning, limitations, confidence ('low' \| 'medium' \| 'high' \| 'none'), weights, excluded models with reasons, generation timestamp.

## 5. Execution-Mode Handling

| Mode | Behaviour |
|---|---|
| `recommendation-only` (default) | Suggests a model but never changes the user's current model silently |
| `automatic selection` (opt-in) | Selects recommended model before next request, explains why, respects task/privacy settings, never switches mid-response, never local→hosted, never unlabelled fallback, preserves conversation history |
| Manual selection | Always wins over recommendations; user can pick any executable model |

**Auto-selection guards:** Never when streaming, never local→hosted, never hosted→local unless explicitly preferred, never for image tasks to a non-vision model, never when no suitable model exists. Shows labelled notice with reasoning.

## 6. Cost / Privacy Controls

- **Actual pricing metadata** used when available; `last_cost_refresh` tracks when it was last refreshed
- **Unknown price ≠ free.** Unknown is neutral, never zeroed.
- **Free tiers** declared by provider metadata are the only zero-cost evidence
- **Local inference makes no paid call** — this is a factual statement, not a price invention
- **Preferences:** lowest known cost, fastest known option, local-only, hosted preferred, balanced, manual selection
- **Never auto-switch** to a paid hosted model without user permission
- **Never make paid inference calls** during recommendations

## 7. Hardware-Aware Local Recommendations

Integrates with Phase 6 device assessment (client-side only):

- WebGPU availability
- WASM support
- Approximate device memory
- Browser storage quota
- Installed models + quantization info
- Estimated runtime requirements (50% overhead + 256 MB base)

**Clearly differentiates:**
- Installable local candidate (weights + config not yet installed)
- Installed local model (in `localStorage` inventory)
- Runtime-ready local model (installed + compatible quantization)
- Currently loaded local model (in-use in current conversation)

**Never auto-installs** models. **Never loads multiple large models** just to compare them.

## 8. User Settings

Added to existing `AppSettings` with browser-localStorage persistence (same architecture as existing settings):

| Setting | Type | Default | Description |
|---|---|---|---|
| `orchestrationRecommendationOnly` | `boolean` | `true` | Recommend a model but never change the current one |
| `orchestrationAutomaticSelection` | `boolean` | `false` | Opt-in: select recommended model before requests |
| `orchestrationExecutionPreference` | `'balanced' \| 'local-only' \| 'hosted' \| 'privacy-first'` | `'balanced'` | Preferred execution mode |
| `orchestrationCostPreference` | `'lowest' \| 'fastest' \| 'local-only' \| 'hosted preferred' \| 'balanced' \| 'manual'` | `'balanced'` | Cost-aware ranking preference |
| `orchestrationDefaultTask` | `TaskId` | `'general'` | Task shown in Model Intelligence panel on startup |
| `orchestrationManualOverride` | `boolean` | `true` | Manual selection always wins when true |

Settings reuse the existing `SettingsProvider` / `useSettings` hook and `SETTINGS_KEY` localStorage key. No database migrations. No provider API keys or device details exposed to backend.

## 9. Chat Integration

The orchestration layer wires into the existing `ChatWorkspace` / `Composer` flow:

- **Preserves streaming** — orchestration runs before send, never intercepts mid-response
- **Preserves local inference routing** — local models route through `streamLocalChat`; hosted through `streamChat`
- **Preserves conversation model restoration** — existing `restoreConversationModel` logic unchanged
- **Preserves model cancellation** — existing `chat.stop` behaviour preserved
- **Preserves provider metadata** in responses
- **Preserves image input handling** — Composer auto-switches to first vision model on image attach (existing behaviour, guarded against panel conflicts)
- **Preserves local-only execution restrictions** — `localMode` flag blocks document sending to local models
- **Preserves existing provider fallback semantics** — never silently drops context

**Guarded pre-send auto-selection** (opt-in only): before `chat.send()`, if automatic selection is enabled, the system recommends a model and may auto-select it, subject to all guards (not streaming, not local→hosted, not unlabelled, etc.). The user always sees the model change explanation.

## 10. Benchmark Design

Records **device-local only** measurements; no conversation content, no external calls.

| Tracked field | Description |
|---|---|
| `timeToFirstTokenMs` | When genuinely measured |
| `tokensPerSecond` | Over the measured run |
| `totalDurationMs` | Generation duration |
| `loadTimeMs` | Model load time |
| `backend` | `webgpu` \| `wasm` \| `cpu` |
| `deviceClass` | `LOW RESOURCE` \| `STANDARD` \| `HIGH RESOURCE` |
| `promptTokens` / `outputTokens` / `outputChars` | Synthetic probe only |
| `measuredAt` | Epoch ms |
| `probe` | Short deterministic prompt label (`'probe-greeting'`, `'probe-count'`) |

**Benchmarks:** Optional local deterministic tests using short prompts (e.g. "Reply with the single word: ready", "Count from 1 to 10, separated by commas, then stop"). Explicitly user-triggered via existing mechanisms. Stores timings/backend/device class only — never prompt/content in telemetry. Labels history with device and measurement conditions.

## 11. Exact Tests and Results

### Backend
- **288 passed**, 1 skipped (OCR `FutureWarning`, pre-existing)
- All existing provider routing, Hugging Face allowlist, and rate-limit behaviour unchanged
- New orchestration tests: 11 tests, all passing (deterministic synthetic metadata only, no paid inference)

### Frontend
- **82 passed** across 7 test files (`models`, `guest-store`, `brand`, `stream`, `local-models` 20, `hub` 14, `local-inference` 28)
- **New:** `orchestration.test.ts` (27 tests) — classification, explicit override, scoring, unknown handling, unverified filtering, local-only, hardware, context, cost, manual override, auto-opt-in, no silent fallback, no local→cloud, Qwen/installed/image regressions
- `npm run lint` clean
- `npm run typecheck` clean
- `npm run build` production build passes (Turbopack, all routes prerendered)

## 12. Bugs Discovered

- Fixed syntax bug `TaskType.TECHNICAL_DOCUMENTATION = "documentation"` → dict entry `{"documentation"}` in `task_classification.py`
- Fixed broken parenthesised boolean in `_is_local_model` in `recommendation_engine.py` (was outside parentheses)
- Fixed `_model_has_vision` enum/string matching to accept `vision_capable` / `vision` / `capabilities.vision` / `image_types`
- Fixed `_model_supports_tools` / `_needs_tool_calling` integration
- Fixed `_is_local_model` attribute access via `getattr` (missing attribute no longer crashes)
- Fixed tautological `(webgpu or not webgpu)` branch in `_score_hardware_compatibility` → simplified to runtime-ready evidence only
- Fixed missing `installable` attribute crash via `getattr(model, "installable", None)` in hard-filter path
- Fixed cost-preference scoring: unknown price is never treated as free

## 13. Files Modified

| File | Change |
|---|---|
| `backend/app/services/recommendation_engine.py` | Full rewrite: hard-filter helpers, scoring factors, cost-aware routing, verification-state construction, reasoning/limitations/confidence; tautology fix |
| `frontend/lib/orchestration.ts` | New: client-side task taxonomy, capability profile builder, weighted scoring, hard filters, explanations, auto-select eligibility guard, benchmark records + synthetic probes, local storage persistence |
| `frontend/components/chat/ModelIntelligence.tsx` | New: Model Intelligence panel (task selector + recommended card + alternatives + explanation + manual override note) |
| `frontend/components/chat/ChatWorkspace.tsx` | Integrated orchestration: device detection via `detectDeviceCapabilities`, recommendation memo, guarded pre-send auto-selection, ModelIntelligence panel wired into composer, auto-notice on model change |
| `frontend/hooks/useSettings.tsx` | Added 6 orchestration preference fields with safe defaults/merge |
| `frontend/components/settings/SettingsPanel.tsx` | Added "Model orchestration" section (before About) with toggles, chips, and task selector |
| `frontend/app/globals.css` | Added Model Intelligence panel CSS (`.model-intel`, chips, cards, alt lists, excluded details) |
| `backend/tests/test_orchestration.py` | New: 11 deterministic orchestration tests (hard filters, scoring, verification, cost, empty catalogue, installed-local, guards) |
| `frontend/tests/orchestration.test.ts` | New: 27 benchmark/storage/score/guard tests using real LocalInstall shape |

## 14. Remaining Limitations

- Orchestration is **client-side only**; browser-local model availability cannot be predicted server-side
- Keyword heuristics for task suggestion are **best-effort only**; never claim accurate semantic classification
- No measured intelligence or quality benchmark — scores are **heuristics over metadata**, not quality claims
- Auto-selection is **opt-in**; default is recommendation-only to preserve user control
- Cost metadata may be **absent** for many models; unknown is neutral, never free
- Local model installation is a **manual browser action**; orchestration never auto-installs
- Benchmarks are **short deterministic probes**; not a replacement for comprehensive evaluation
- Panel CSS reuses existing design tokens; full theming integration may need future polish

## 15. Recommended Next Phase

1. **User onboarding**: gentle intro to Model Intelligence panel, auto-selection opt-in flow, and explanation of verification states
2. **Backend refresh endpoint** (optional): lightweight `GET /api/model-metadata-refresh` to update `cost_per_token` / `last_cost_refresh` from provider side, called from a periodic client heartbeat if desired
3. **Extended hardware profiles**: add WebGPU adapter logging for future fine-grained compatibility scoring
4. **Benchmark expansion**: add user-triggered deterministic local benchmarks via existing `streamLocalChat` hook, with opt-in consent UI
5. **A/B test auto-selection**: controlled rollout of automatic selection mode with exit-survey to measure preference vs. manual override rates
6. **Image-task integration**: ensure Model Intelligence panel's vision task selector correctly gates image input flow through Composer's existing vision model switching
7. **Settings migration path**: if future versions need persistence across browsers, add optional Supabase-backed migration (read-only, user-initiated)