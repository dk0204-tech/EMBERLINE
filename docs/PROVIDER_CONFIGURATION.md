# Provider configuration

Emberline supports independent inference providers. **xAI (Grok)** and **Groq** are different companies with different APIs, keys and model IDs. Groq models are not available through xAI, and the reverse is also true. **Hugging Face Inference Providers** is a separate hosted routing service with its own token, allowlist and billing.

All keys are read only by the backend. Never add them to Vercel, `NEXT_PUBLIC_*`, browser storage, commits or logs.

## Capability matrix

| Provider | Env key | Public model ID | Default remote ID | Vision | Streaming |
| --- | --- | --- | --- | --- | --- |
| xAI | `XAI_API_KEY` | `XAI_MODEL` value (default `grok-4.7`) | same | Grok 3/4 names | yes |
| Google | `GEMINI_API_KEY` | `GEMINI_MODEL` value (default `gemini-3.8-flash`) | same | yes | yes |
| Groq text | `GROQ_API_KEY` | `groq-text` | `openai/gpt-oss-120b` | no | yes |
| Groq vision | `GROQ_API_KEY` | `groq-vision` | `qwen/qwen3.8-27b` | yes | yes |
| Hugging Face | `HF_TOKEN` + `HF_HOSTED_ENABLED` | `hf:<org/model>` | `<org/model>:<provider>` | if the model accepts images | yes |

The catalog is built at request time from configured keys. A provider with no key is listed in the status panel as **Not configured** and its models do not appear in the picker.

## Default routing order

`GET /api/v1/models` returns only configured models. The default is the first configured model in this order: Gemini, xAI, Groq, Hugging Face. Default vision uses the first configured vision-capable model. `HF_HOSTED_DEFAULT_MODEL` orders the hosted models among themselves; it does not move hosted inference ahead of an existing cloud provider.

The user's explicit model choice always wins. An unknown model or a text-only model with an image returns a clear `400`; the router never silently substitutes another model.

## Fallback

Fallback is disabled unless both are true:

1. `ALLOW_PROVIDER_FALLBACK=true` on the backend.
2. The client sends `allow_fallback: true` for that request.

The fallback must be configured and support the requested capability. Before switching, the stream emits a `warning` event and a `provider` event with the provider and model actually used. The final answer's model label is the model that produced it.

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

## Model Hub discovery

`/models` discovers public repositories through `GET /api/v1/models/discover`. Discovery is read-only metadata and is separate from inference. It works without a Hugging Face token; `HF_TOKEN` is used only when present and sent only to `huggingface.co` and `router.huggingface.co`.

- Search, filters and sorts use documented Hub parameters (`search`, `pipeline_tag`, `author`, `library`, `inference_provider`, `filter=license:<id>`, and `sort`/`direction`).
- Pages are 20 by default and 50 maximum, using the Hub's real cursor from the `Link` header.
- Hosted availability comes from the Inference Providers router list, with `inferenceProviderMapping` as a fallback.
- `HOSTED READY` means metadata suggests a compatible live provider. It does not mean the model is enabled or that inference has been verified.
- `LOCAL CANDIDATE` means a chat model of at most 4B parameters in a transformers/ONNX repository with a known licence. Nothing is downloaded until an operator explicitly validates a local path; the existing Qwen browser model is unchanged.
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
