# Provider configuration

Emberline supports three independent inference providers. **xAI (Grok)** and **Groq** are different companies with different APIs, keys and model IDs. Groq models are not available through xAI, and the reverse is also true.

All keys are read only by the backend. Never add them to Vercel, `NEXT_PUBLIC_*`, browser storage, commits or logs.

## Capability matrix

| Provider | Env key | Public model ID | Default remote ID | Vision | Streaming |
| --- | --- | --- | --- | --- | --- |
| xAI | `XAI_API_KEY` | `XAI_MODEL` value (default `grok-4.7`) | same | Grok 3/4 names | yes |
| Google | `GEMINI_API_KEY` | `GEMINI_MODEL` value (default `gemini-3.8-flash`) | same | yes | yes |
| Groq text | `GROQ_API_KEY` | `groq-text` | `openai/gpt-oss-120b` | no | yes |
| Groq vision | `GROQ_API_KEY` | `groq-vision` | `qwen/qwen3.8-27b` | yes | yes |

The catalog is built at request time from configured keys. A provider with no key is listed in the status panel as **Not configured** and its models do not appear in the picker.

## Default routing order

`GET /api/v1/models` returns only configured models. The default is the first configured model in this order: Gemini, xAI, Groq. Default vision uses the first configured vision-capable model.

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
