# Provider configuration

Emberline supports independent inference providers. **xAI (Grok)** and **Groq** are different companies with different APIs, keys and model IDs. Groq models are not available through xAI, and the reverse is also true. **Hugging Face Inference Providers** is a separate hosted routing service with its own token, allowlist and billing.

All keys are read only by the backend. Never add them to Vercel, `NEXT_PUBLIC_*`, browser storage, commits or logs.

## Capability matrix

| Provider | Env key | Public model ID | Default remote ID | Vision | Streaming |
| --- | --- | --- | --- | --- | --- |
| xAI | `XAI_API_KEY` | `XAI_MODEL` value (default `grok-4.7`) | same | Grok 3/4 names | yes |
| Google | `GEMINI_API_KEY` | `dk_alpha` (legacy `GEMINI_MODEL` value) | `GEMINI_MODEL` (default `gemini-3.8-flash`) | yes | yes |
| Groq text | `GROQ_API_KEY` | `dk_beta` (legacy `groq-text`) | `GROQ_TEXT_MODEL` (default `openai/gpt-oss-120b`) | no | yes |
| Groq vision | `GROQ_API_KEY` | `dk_gamma` (legacy `groq-vision`) | `GROQ_VISION_MODEL` (default `qwen/qwen3.8-27b`) | yes | yes |
| Browser local | none | `dk_delta` (legacy `local:qwen2.5-0.5b-instruct`) | `onnx-community/Qwen2.5-0.5B-Instruct` (Transformers.js) | no | yes |
| Hugging Face | `HF_TOKEN` + `HF_HOSTED_ENABLED` | `hf:<org/model>` | `<org/model>:<provider>` | if the model accepts images | yes |

The catalog is built at request time from configured keys. A provider with no key is listed in the status panel as **Not configured** and its models do not appear in the picker.

Curated capability metadata is tied to known provider model IDs. An unknown custom `XAI_MODEL`, `GEMINI_MODEL`, `GROQ_TEXT_MODEL` or `GROQ_VISION_MODEL` is treated conservatively as text-only with a 32k context and 4k output limit. A configured model ID that does not support image input therefore cannot inherit a vision claim. Groq's `qwen/qwen3.8-27b` carries the `preview` flag.

## Default routing order

`GET /api/v1/models` returns only configured models. The default is the first configured model in this order: Gemini, xAI, Groq, Hugging Face. Default vision uses the first configured vision-capable model. `HF_HOSTED_DEFAULT_MODEL` orders the hosted models among themselves; it does not move hosted inference ahead of an existing cloud provider.

The user's explicit model choice always wins. An unknown model or a text-only model with an image returns a clear `400`; the router never silently substitutes another model.

## Fallback

Fallback is disabled unless both are true:

1. `ALLOW_PROVIDER_FALLBACK=true` on the backend.
2. The client sends `allow_fallback: true` for that request.

The fallback must be configured and support the requested capability. Only transient failures (`provider_timeout`, `hf_timeout`, `provider_rate_limited`, `provider_unavailable`, `hf_stream_interrupted`) are eligible. Authentication failures, capability mismatches and bad requests never switch provider. The generic fallback switch only permits free-tier candidates; a paid provider is never selected automatically by this switch. Before switching, the stream emits a `warning` event and a `provider` event with the provider and model actually used. The final answer's model label is the model that produced it. Local models never fall back to hosted models.

## Status endpoint

`GET /api/v1/health/providers` returns, per provider:

- `configured` — a key exists on the server.
- `available` — the last health check succeeded.
- `credentials_valid` — the key was accepted by the provider ping. This does not prove the configured model exists.
- `model_verified` — reserved for a model-level check; currently `false`, because the ping does not call the model.
- `capabilities` — `text`, `vision`, `streaming` where supported.
- `models` — public ID, remote ID and vision flag.
- `last_checked` — UTC timestamp.

`?refresh=true` forces a new check. Results are cached for `PROVIDER_HEALTH_TTL_SECONDS` (default 300). A failed check never returns provider response bodies.

## xAI setup

1. Create a key at https://console.x.ai.
2. Set `XAI_API_KEY` and optionally `XAI_MODEL` on the backend.
3. The adapter uses the OpenAI-compatible endpoint at `https://api.x.ai/v1/chat/completions` with SSE streaming.
4. Image input is sent as a `data:` URL in an `image_url` content part. JPEG, PNG and WebP are accepted.
5. xAI usage is paid through xAI credits. The UI labels it as **Billed through xAI credits**; it is not advertised as free.
6. A `429` maps to `provider_rate_limited`; `401/403` to `provider_auth_failed`; `404` to `model_not_available`.

## Gemini setup

1. Create a key at https://aistudio.google.com/apikey.
2. Set `GEMINI_API_KEY` and `GEMINI_MODEL`.
3. The adapter calls `https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse`.
4. Images are sent as inline base64 data.
5. Free-tier availability and quotas change. Confirm the model in AI Studio and do not assume a free allocation.
6. Safety blocks return `content_filtered` with a user-safe message.

## Groq setup

1. Create a key at https://console.groq.com/keys.
2. Set `GROQ_API_KEY`, `GROQ_TEXT_MODEL` and `GROQ_VISION_MODEL`. The default text model is `openai/gpt-oss-120b`; `llama-3.3-70b-versatile` was retired for free/developer tiers on 2026-08-16.
3. The adapter calls `https://api.groq.com/openai/v1/chat/completions` with SSE streaming.
4. The text and vision models are separate public IDs so the UI never advertises vision on a text-only model.
5. Groq's free tier has per-minute and per-day limits. A `429` maps to `provider_rate_limited`.

## Hosted audio

Audio is a separate domain. It never uses `ChatProvider`, `POST /api/v1/chat/stream` or a chat-completions model, and audio model IDs never appear in the chat selector. `GET /api/v1/audio/models` lists only adapters present in this release. Each entry states its real task, formats, limits, voices and evidence; availability requires the provider key on the server.

| Provider | Task | Env key | Endpoint | Default model | Documented limits |
| --- | --- | --- | --- | --- | --- |
| Groq | Transcription | `GROQ_API_KEY` | `POST https://api.groq.com/openai/v1/audio/transcriptions` | `whisper-large-v3` | 25 MB free tier, 0.01 s minimum, flac/mp3/mp4/mpeg/mpga/m4a/ogg/wav/webm |
| Groq | Speech | `GROQ_API_KEY` | `POST https://api.groq.com/openai/v1/audio/speech` | `canopylabs/orpheus-v1-english` | 200 characters, WAV output |
| xAI | Transcription | `XAI_API_KEY` | `POST https://api.x.ai/v1/stt` | `grok-voice-transcribe-2.0` | 500 MB maximum; container formats auto-detected |
| xAI | Speech | `XAI_API_KEY` | `POST https://api.x.ai/v1/tts` | `tts` | 60,000 characters; `language` required; `mp3`/`wav`/`pcm`/`mulaw`/`alaw` output |
| Gemini | Speech | `GEMINI_API_KEY` | `POST https://generativelanguage.googleapis.com/v1beta/interactions` | `gemini-3.8-flash-tts` | Unary WAV, 24 kHz mono PCM, documented prebuilt voices, `store: false` |
| Hugging Face | Transcription | `HF_TOKEN` + `HF_AUDIO_ALLOWED_MODELS` | `POST https://router.huggingface.co/v1/audio/transcriptions` | allowlisted repo | Only operator-allowlisted audio repos; OpenAI-compatible multipart |

Rules enforced by the backend:

- A named model must be in the executable audio catalogue. If it is unavailable, the request fails with `audio_model_unavailable`; no fallback and no silent substitution.
- Uploads are validated from bytes before the provider call: magic bytes, declared MIME agreement, size, duration, sample rate, channel count, encoding and structural corruption. Caps come from `AUDIO_MAX_UPLOAD_MB`, `AUDIO_MAX_DURATION_SECONDS`, `AUDIO_MIN_DURATION_SECONDS`, `AUDIO_MIN_SAMPLE_RATE`, `AUDIO_MAX_SAMPLE_RATE` and `AUDIO_MAX_CHANNELS`.
- Audio bytes stay in process memory for the request and are not persisted or logged. `POST /api/v1/audio/transcriptions` saves only the transcript text, and only when a signed-in caller sends `persist=true` and `DATABASE_URL` is configured.
- `GET /api/v1/audio/voices` returns only documented voices or a provider-returned list. Provider metadata failures do not invent a voice.
- Speech responses are audio bytes with `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `X-Audio-Model` and `X-Audio-Provider`. Errors are sanitised; upstream bodies are not returned.
- Per-user and global concurrency leases plus the `audio` and `speech` rate-limit buckets bound upstream load.

Hugging Face audio discovery is metadata-only unless an operator lists the repository in `HF_AUDIO_ALLOWED_MODELS`. Audio repos are labelled `HOSTED READY` only when that allowlist entry, `HF_TOKEN` and a live audio provider mapping agree; otherwise they stay `LOCAL CANDIDATE`, `DISCOVERABLE`, `GATED` or `UNSUPPORTED`. No local audio worker ships in this release, so `LOCAL CANDIDATE` is never executable and `local-only` audio preferences exclude hosted models rather than substituting one.

No audio accuracy, latency or quality benchmark is recorded, so the UI makes none.

## Model Hub discovery

`/models` discovers public repositories through `GET /api/v1/models/discover`. Discovery is read-only metadata and is separate from inference. It works without a Hugging Face token; `HF_TOKEN` is used only when present and sent only to `huggingface.co` and `router.huggingface.co`.

- Search, filters and sorts use documented Hub parameters (`search`, `pipeline_tag`, `author`, `library`, `inference_provider`, `filter=license:<id>`, and `sort`/`direction`).
- Pages are 20 by default and 50 maximum, using the Hub's real cursor from the `Link` header.
- Hosted availability comes from the Inference Providers router list, with `inferenceProviderMapping` as a fallback.
- `HOSTED READY` means metadata suggests a compatible live provider. It does not mean the model is enabled or that inference has been verified.
- `LOCAL CANDIDATE` means a chat model of at most 4B parameters in a transformers/ONNX repository with a known licence. Nothing is downloaded until an operator explicitly validates a local path; the existing Qwen browser model is unchanged.
- Audio pipeline repos (ASR, TTS, audio classification, audio-to-audio, VAD) are discovered separately. They never enter the chat catalogue. Hosted audio readiness requires an explicit `HF_AUDIO_ALLOWED_MODELS` entry; local audio remains a candidate label only.
- `UNSUPPORTED`, `GATED` and `UNKNOWN` remain discoverable but cannot be selected in chat.

No discovery request starts inference. No saved model becomes executable. To enable a hosted model, follow the allowlist steps below, then restart the backend and verify with a real message.

### Activation states

A Hub detail view reports one lifecycle state: `DISCOVERED`, `HOSTED_READY`, `LOCAL_CANDIDATE`, `CONFIGURATION_REQUIRED`, `CONFIGURED_UNVERIFIED`, `MODEL_VERIFIED`, `INFERENCE_VERIFIED` or `UNAVAILABLE`.

- Provider metadata can confirm a model id and reach `MODEL_VERIFIED`.
- Only an explicit operator inference check can reach `INFERENCE_VERIFIED`.
- `CONFIGURATION_REQUIRED` means the model passed hosted metadata validation but is absent from `HF_HOSTED_ALLOWED_MODELS`.
- A provider outage keeps the last valid catalogue and does not turn a previously verified model into an inference failure.

The detail view shows a copyable environment snippet for the missing allowlist entry. It contains the repository id, an optional provider pin from Hub metadata, and no token. Emberline never edits Render configuration.

### Explicit inference check

Use this only after checking provider pricing and credits. It makes one request and does not retry.

```bash
cd backend
# Optional: set HF_INFERENCE_VERIFICATION_FILE to a writable path first.
python scripts/verify_hosted_model.py \
  --model org/model \
  --provider together \
  --confirm-paid-request
```

`--provider` is optional; if present it must match the validated pin. The output and the optional record contain the model, provider, timestamp, success or failure category, response status and duration. No prompt or response text is stored. A failed check never marks the model inference-verified.

The command is not called at startup, during discovery, by model listing, by the frontend or by CI.

## Hugging Face hosted setup

1. Create a fine-grained token at https://huggingface.co/settings/tokens with the **Make calls to Inference Providers** permission.
2. Set `HF_TOKEN`, `HF_HOSTED_ENABLED=true` and `HF_HOSTED_ALLOWED_MODELS`.
3. Allowed entries are `org/model`, or `org/model@provider` to pin one provider. Only these entries are registered; a public Hub model is never assumed to have hosted inference.
4. The backend reads `inferenceProviderMapping` from the Hub for each entry. A model is registered only when it has a `live` text-generation provider (`conversational`, `text-generation`, `text2text-generation` or `image-text-to-text`), a valid `providerId`, an acceptable licence (not `unknown` or `other`) and is not gated.
5. Public ids look like `hf:org/model`. The router id is `org/model:provider`, which pins the provider. The provider model id and licence appear in the model metadata but not in the id the client sends.
6. Requests go to `https://router.huggingface.co/v1/chat/completions`. Streaming uses SSE; cancellation closes the upstream response.
7. Billing: free accounts get no monthly Inference Providers credit. PRO accounts get a small monthly credit. Extra usage is pay-as-you-go at the provider's rate. Confirm current pricing before enabling.
8. Error mapping: `401/403` → `provider_auth_failed`; gated model → `hf_model_gated`; `402` or a credit message → `hf_insufficient_credits`; `429` → `provider_rate_limited`; `404` → `model_not_available`; timeout → `hf_timeout`; a broken stream after text → `hf_stream_interrupted`.

Discovery failures never stop the backend. `GET /api/v1/models` reports them under `hosted_discovery.errors`, keyed by model id.

## Model identifier changes

Provider catalogs change. Before deployment:

1. Open the provider's current model list.
2. Update the matching environment variable. Do not change code for a new model name.
3. Restart the backend.
4. Run `GET /api/v1/models` and `GET /api/v1/health/providers?refresh=true`.
5. Send one real message and confirm the `meta` SSE event names the expected provider and model.

If a model ID is retired, requests return `model_not_available`; the router does not fall back to another model silently.

## Live verification

The repository's automated tests mock HTTP and do not prove a live provider works. To verify a provider you need its key:

```bash
curl -N http://127.0.0.1:8000/api/v1/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Reply with the single word: verified"}]}'
```

Check that `event: meta` shows the expected provider and model, text streams, and `event: done` ends the response. Then select each configured model in the UI and repeat.

## Generation profiles and reasoning controls (Phase 10.4)

Generation parameters are resolved in `app/services/generation_profiles.py`; provider adapters no longer hard-code one payload for every model. The profile uses curated limits only when the configured underlying model id matches the documented model. A custom configured model id fails closed to conservative 32k context / 4k output limits and no reasoning controls.

| Identity | Provider / model | Context | Model output limit | Profile controls |
| --- | --- | --- | --- | --- |
| `dk_alpha` | Gemini `gemini-3.8-flash` | 1,048,576 | 65,536 | Fast/Balanced/Deep -> `thinkingLevel` LOW/MEDIUM/HIGH; no temperature or topP (ignored by this model generation) |
| `dk_beta` | Groq `openai/gpt-oss-120b` | 131,072 | 65,536 | Fast/Balanced/Deep -> `reasoning_effort` low/medium/high; `include_reasoning: false`; no `reasoning_format` |
| `dk_gamma` | Groq `qwen/qwen3.8-27b` | 131,072 | 16,384 | Fast/Balanced/Deep -> `reasoning_effort` none/medium/high; `reasoning_format: hidden`; no `include_reasoning`; 2,048 input tokens per image |
| `dk_delta` | Browser-local Qwen2.5 0.5B | 4,096 | 256 | No cloud reasoning controls; lightweight local only; no silent hosted switch |

Response lengths reserve 1,024 (concise), 4,096 (standard) or 8,192 (detailed) completion tokens, never above a model's audited limit. The reserved output budget, safety margin, system/custom instructions, document context, image estimates and role overhead are deducted from the actual context window before messages are allocated. Oversized current input returns `413 input_too_large`; it is never clipped. For Groq the completion field is `max_completion_tokens` (not deprecated `max_tokens`). Raw reasoning is hidden: GPT-OSS receives `include_reasoning: false` and never `reasoning_format`; Qwen receives `reasoning_format: hidden` and never `include_reasoning`; Gemini thought parts are filtered. Groq streaming emits only `delta.content`, so separate reasoning fields are ignored even if returned.

Image budgets are provider-specific. Groq Qwen 3.8 27B vision uses **2,048 input tokens per image** per Groq documentation. Gemini keeps the generic conservative **1,600 tokens per image** until Gemini's per-image accounting is verified; Groq's Qwen value is not applied to Gemini. A chat request accepts at most **three images**; a fourth image is rejected before any provider call (`413 content_too_large`). Oversized images are rejected by the 15,000,000-base64-character schema/runtime cap. Output reservation, safety margin, system instructions and custom instructions remain deducted before image and text turns are allocated.

`GET /api/v1/models` now includes a secret-free `generation` object per entry with supported modes/lengths, per-length output budgets, reasoning capability and context limits. Browser-local `dk_delta` limits and warnings are exposed by the frontend model metadata. Recommended models are heuristic only; manual selection always wins and no provider switch is automatic.

Live verification is still required after deployment: confirm each configured provider accepts the selected payload, reasoning fields and completion field. Automated mocks verify payload construction and parsing only, not live answer quality.
