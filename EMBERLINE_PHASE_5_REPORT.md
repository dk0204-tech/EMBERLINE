# Emberline Phase 5 — Model activation, execution readiness and runtime verification

Date: 2026-12-14. Branch: `main`. Base commit: `b250a13` (`Add Hugging Face Model Hub discovery`). Phase 5 changes are uncommitted, as requested.

No paid inference request was made. No provider key was configured or changed. No database migration, provider registry or application route was added.

## 1. Implementation details

Phase 5 connects the Model Hub to the existing executable catalogue without adding discovered models to it.

Backend:

- `app/services/model_status.py` **(new)** defines the lifecycle states, readiness levels, configuration snippet and a file-backed inference verification record.
- `ModelRouter` reads the verification record and adds status, timestamps and readiness metadata to `/api/v1/models` and `/api/v1/health/providers`.
- `GET /api/v1/models/discover` now attaches the current execution state to each card. It reads only the cached catalogue; it does not refresh or call inference.
- `GET /api/v1/models/discover/{model_id}` now returns `status` and an activation object with readiness, reasons and a copyable configuration snippet.
- `scripts/verify_hosted_model.py` **(new)** performs one explicitly approved inference check. It is not imported by the app and never runs in startup, discovery, listing, tests or CI.
- `HF_INFERENCE_VERIFICATION_FILE` **(new setting, empty by default)** points to an operator-owned JSON record. Missing or invalid files mean "not inference-verified".

Frontend:

- Model detail shows the lifecycle state, six readiness checks, timestamps and the latest failed attempt without any prompt or answer text.
- A configuration-required model shows `HF_HOSTED_ENABLED` and `HF_HOSTED_ALLOWED_MODELS` with a copy button and an optional provider pin from Hub metadata. No token is shown.
- Model cards show the lifecycle state and avoid claiming inference from metadata.
- The existing composer selector now shows provider, execution mode, verification state, vision and context for the selected model. Only the executable catalogue is selectable. Local Qwen remains appended independently.
- The detail panel has a **Reload server status** action for after an operator edits the server configuration. It calls the existing rate-limited `GET /api/v1/models?refresh=true`.

No second registry, no admin route and no frontend activation endpoint exists.

## 2. Model status lifecycle

| State | Rule |
| --- | --- |
| `DISCOVERED` | Found on the Hub, chat-compatible or not enough metadata, with no stronger execution state |
| `HOSTED_READY` | Provider mapping and licence qualify, but hosted inference is off on this server |
| `LOCAL_CANDIDATE` | At most 4B parameters, chat task, transformers/ONNX, known licence; not installed or tested |
| `CONFIGURATION_REQUIRED` | Hosted inference is enabled but this repository is not in the allowlist |
| `CONFIGURED_UNVERIFIED` | In the executable catalogue, but model metadata verification is incomplete |
| `MODEL_VERIFIED` | Provider metadata confirms the configured model id or hosted mapping |
| `INFERENCE_VERIFIED` | A matching explicit operator inference check succeeded |
| `UNAVAILABLE` | Gated, unsupported, missing from provider metadata, or the provider is known down |

Precedence: a known provider outage or missing model wins over a previous inference record. A failed record never sets `INFERENCE_VERIFIED`. A record only matches when public model id, downstream provider and provider model id all match the current executable mapping. This prevents an old provider pin from verifying a new mapping.

Readiness fields are separate booleans: Hub discovery, provider mapping, hosted route connectivity, model id, hosted configuration and actual inference. `null` means not checked, not failed.

## 3. Activation behaviour

`HF_HOSTED_ALLOWED_MODELS` remains the only activation authority. There is no admin role, so Phase 5 adds no privileged endpoint. A normal frontend user cannot change the environment, add a model, pin a provider or mark inference verified.

For a hosted-ready model that is not enabled, the detail view:

1. states that server configuration is required;
2. shows the repository id and optional provider pin;
3. shows a copyable environment snippet:
   `HF_HOSTED_ENABLED=true` and `HF_HOSTED_ALLOWED_MODELS=<repo>`;
4. states that a restart and catalogue reload are required;
5. never includes `HF_TOKEN` or a provider secret;
6. never edits Render or any hosted configuration.

After the operator changes the allowlist and restarts, **Reload server status** or `?refresh=true` re-reads the catalogue. If the model passes validation it becomes selectable in chat. Discovery never adds it automatically.

Hosted execution remains pinned by the validated downstream provider. The snippet's optional provider pin comes from live Hub provider metadata, not from user input.

## 4. Explicit inference verification

Command, from `backend/`:

```bash
python scripts/verify_hosted_model.py \
  --model org/model \
  --provider together \
  --confirm-paid-request
```

Safety properties:

- Requires `--confirm-paid-request`; without it the script exits with code 2.
- Requires an already configured, allowlisted model that passes Hub mapping validation.
- Optional `--provider` must match the validated pin.
- Makes exactly one short non-streaming request with a fixed prompt and at most 16 output tokens.
- Does not retry.
- Maps authentication, insufficient credits, unsupported/gated model, timeout, rate limit and other failures to separate attempt statuses.
- Records only public model id, repository id, downstream provider, provider model id, timestamp, attempt status, response status, duration and a stable error code.
- Stores no prompt, response text, token, header or URL with query.
- Only `status: "success"` sets `INFERENCE_VERIFIED` and its timestamp.

The record is written atomically with owner-only permissions where the platform supports it. `HF_INFERENCE_VERIFICATION_FILE` defaults to empty, so no model is inference-verified by default.

## 5. Security controls

- Existing allowlist and pinned-provider validation are unchanged.
- No frontend-supplied provider id reaches the router. The optional pin in the snippet is server-derived metadata.
- No activation endpoint, admin endpoint or environment mutation exists.
- `HF_TOKEN` is never included in status, snippet, verification record, logs or API responses. Tests assert its absence.
- Verification records copy only an allowlist of fields; unknown fields such as `prompt`, `response`, `token` and `authorization` are discarded.
- The verification file is size-bounded and read defensively. Invalid JSON, invalid timestamps, unknown statuses and oversized files result in no verification, never an exception.
- Provider metadata still never proves inference. Status labels enforce that separation.
- A Hub/catalogue outage keeps the last valid catalogue and its status. The existing outage handling is preserved.
- Model listing remains independent from discovery. Discovery errors do not remove executable models.

## 6. Test results

Backend full suite:

```text
272 passed, 1 skipped
```

The skipped test is the pre-existing environment-dependent OCR test. The warning is the pre-existing PyMuPDF `fitz` deprecation warning.

The new `tests/test_phase5_activation.py` covers:

- discovered but inactive models;
- hosted-ready vs configuration-required;
- allowlisted but unverified models;
- metadata-verified models;
- inference-verified models;
- provider and provider-model mismatch;
- provider outage precedence;
- catalogue outage preserving valid status;
- gated and unsupported models;
- failed inference records never verifying;
- configuration snippets without secrets;
- no activation route;
- API detail and card execution status;
- record sanitisation and malformed files.

Existing Gemini, Groq, xAI, Hugging Face, local Qwen, image generation and Phase 4 suites still pass.

Frontend:

```text
Test Files  6 passed (6)
Tests       60 passed (60)
```

New coverage: model selector metadata, verification wording, context formatting, lifecycle badges, readiness checks, configuration snippet rendering and card execution state.

Also passing:

```text
npm run lint
npm run typecheck
npm run build
```

No dependency or lockfile changed, so `npm ci` was not required. No automated test makes real inference.

## 7. Live verification status

A metadata-only probe was run against the public Hub and Inference Providers router on 2026-12-14. It made no inference request and used no token.

- `Qwen/Qwen4-35B-A3B`: `HOSTED READY`, 8 live providers, mapping confirmed, connectivity not checked, inference not tested. The generated snippet contained the repository id and `@deepinfra` optional pin, with no token.
- `meta-llama/Llama-3.1-8B-Instruct`: gated in the live metadata; state `UNAVAILABLE`.
- `Qwen/Qwen3-8B` and `Qwen/Qwen2.5-7B-Instruct`: `DISCOVERED` with no live provider mapping.
- `microsoft/Phi-3-mini-4k-instruct`: `LOCAL_CANDIDATE`.
- `google/gemma-2-9b-it`: gated; `UNAVAILABLE`.

No model is inference-verified in this environment. That is correct: inference verification requires an operator command, provider credit and an explicit approval, and none was given.

## 8. Remaining limitations

- No live inference was run. `INFERENCE_VERIFIED` is exercised by mocked tests and by the operator procedure only.
- Hosted route connectivity in the readiness list is the cached Hugging Face route health check, not a fresh downstream provider ping. It is `null` until a provider health pass runs.
- The execution catalogue still depends on a server restart after an environment change. **Reload server status** refreshes metadata but cannot change environment variables.
- The inference record is a local file. On multi-instance deployments every instance must see the same writable file; this is not a database-backed, per-user audit log.
- There is no public page that lists every inference attempt. Only the latest attempt and the successful verification timestamp are shown.
- The Model Hub detail and card changes were inspected in the local preview at 1440×900 using live metadata: lifecycle badge, configuration snippet, readiness checks and reload action rendered correctly. The composer selector was checked by unit tests and build, not by a live cloud model, because no provider key is configured.
- Phase 4's Hub count limitation remains: the Hub does not supply a total repository count.
- Local candidacy is still a heuristic. No local model activation or download was added.
- Cloud provider models (Gemini, Groq, xAI) use the same status fields, but only Hugging Face has the operator inference command. Existing provider metadata verification is unchanged.

## 9. Exact files modified

New:

- `backend/app/services/model_status.py`
- `backend/scripts/verify_hosted_model.py`
- `backend/tests/test_phase5_activation.py`
- `frontend/components/hub/LifecycleBadge.tsx`
- `frontend/lib/models.ts`
- `frontend/tests/models.test.ts`
- `EMBERLINE_PHASE_5_REPORT.md`

Modified:

- `backend/app/api/routes/model_hub.py` — execution status, readiness, configuration snippet
- `backend/app/core/config.py` — `HF_INFERENCE_VERIFICATION_FILE`
- `backend/app/providers/router.py` — catalogue lifecycle, timestamps, real inference state
- `backend/.env.example` — verification record setting
- `frontend/lib/hub.ts`, `frontend/lib/types.ts`, `frontend/lib/api.ts` — lifecycle, readiness and refresh types and calls
- `frontend/components/hub/ModelCard.tsx`, `frontend/components/hub/ModelDetailPanel.tsx`, `frontend/components/hub/ModelHub.tsx` — execution status, readiness, snippet, reload
- `frontend/components/chat/Composer.tsx` — selector metadata
- `frontend/app/globals.css` — readiness, snippet and selector styles
- `frontend/tests/hub.test.tsx` — readiness and configuration tests
- `README.md`, `docs/ARCHITECTURE.md`, `docs/PROVIDER_CONFIGURATION.md`, `docs/DEPLOYMENT.md`, `docs/TESTING.md`
