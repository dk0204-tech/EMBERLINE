# Deployment guide

This guide deploys Emberline with free-first services. Steps are ordered so each later step can verify the previous one. Commands assume a POSIX shell; on Windows use Git Bash. Before releasing, complete `docs/RELEASE_CHECKLIST.md` and review `docs/PHASE11_VERIFICATION.md`; do not deploy or apply production migrations without explicit authorization.

## 0. What you need

- A GitHub repository containing this project.
- Accounts: Supabase, Cloudflare, Render, Vercel.
- At least one inference provider: xAI, Google AI Studio, Groq, or Hugging Face Inference Providers.
- Local: Node 20+, Python 3.11–3.13, Docker (for the image build check).

## 1. Create the Supabase project

1. Go to https://supabase.com/dashboard and create a project on the free plan. Save the database password.
2. In **Project Settings → API**, copy:
   - Project URL → `SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_URL`
   - `anon` public key → `SUPABASE_ANON_KEY` and `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - `service_role` key → `SUPABASE_SERVICE_ROLE_KEY` (backend only; never put it in Vercel)
3. In **Project Settings → Database → Connection string**, choose **Session pooler** and copy the URI. It works from Render's IPv4 network:
   `postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres`
   Set `DATABASE_URL` to this value. The backend converts `postgresql://` to `postgresql+asyncpg://`.
4. In **Authentication → Providers**, keep Email enabled. For quick testing, turn off "Confirm email"; for a public deployment, keep confirmation on and configure the site URL.
5. In **Authentication → URL Configuration**, set Site URL to your Vercel URL and add `https://<your-vercel-domain>/**` to redirect URLs. For Phase 11 auth flows, also allow `<site>/auth/callback` and `<site>/auth/confirm` and `<site>/reset-password` as redirect URLs. Email confirmation uses `/auth/confirm`.
6. OAuth is optional. In **Authentication → Providers**, enable only the providers you configure, then set `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS=google` and/or `github` in Vercel. Leave it empty to hide OAuth buttons. No button appears for a provider that is not in that variable.

## 2. Apply the database migration

1. Open **SQL Editor** in Supabase.
2. Paste and run `supabase/migrations/0001_init.sql`, then `supabase/migrations/0002_phase2.sql`, then `0003_safety.sql`. Apply the additive feature migrations from `backend/migrations/` in order: `001_create_pgvector_and_embeddings.sql`, `002_create_collections.sql`, `003_create_audio_transcriptions.sql`, `004_phase11_workspace.sql`, `005_web_search_accounting.sql`. Migration 004 is additive, enables RLS on all Phase 11 tables, adds `conversations.project_id` with `ON DELETE SET NULL`, and uses a per-user unique index on `forge_experiments (user_id, run_id)`. Policies require the referenced parent row to belong to the same user. Migration 005 adds durable web-search accounting tables with RLS enabled and no anon/authenticated policies (default deny; only the backend owner/service role can use them). Run the `postgres-phase11` and `postgres-web-search-accounting` CI jobs or the matching `backend/tests/test_postgres_*.py` tests against a disposable PostgreSQL 16 database before production to verify Up/Down/Up and RLS.
3. Check **Table Editor**: `profiles`, `conversations`, `messages`, `generated_images`, `user_preferences`, `usage_records`, `documents`, `document_chunks`, `rate_counters`, `audio_transcriptions`, plus Phase 11 tables `workspaces`, `projects`, `project_documents`, `memory_entries`, `saved_prompts`, `prompt_versions`, `workflows`, `workflow_steps`, `workflow_runs`, `workflow_run_steps`, `forge_datasets`, `forge_experiments`, `forge_evaluations`, `forge_artifacts` exist.
4. Check **Storage**: create a **private** `generated-images` bucket if the migration did not, with the owner-only policies from `0002_phase2.sql`.
5. Check **Authentication → Policies**: RLS is enabled on every table with owner-only policies.
6. Verify `generated_images` has no base64 column; images are metadata plus a Storage path.
7. Audio has no bucket by design. `audio_transcriptions` stores transcript text only; audio bytes are never persisted.

If you use the Supabase CLI instead: `supabase link --project-ref <ref>` then `supabase db push`.

## 3. Create the AI credentials

### xAI Grok (optional paid provider)

1. Create a key at https://console.x.ai and check the current model list.
2. Set `XAI_API_KEY` and optionally `XAI_MODEL` (default `grok-4.7`).
3. xAI is billed through xAI credits, not a free Gemini/Groq allocation. The UI labels this accurately.
4. xAI and Groq are different services. A Groq key will not work here.

### Google Gemini (text and vision)

1. Open https://aistudio.google.com/apikey and create an API key in a Google Cloud project.
2. Confirm the free-tier model you intend to use in **AI Studio → Models**. The application defaults to `gemini-3.8-flash`; free-tier names and quotas change. Set `GEMINI_MODEL` to a model that currently shows a free tier and supports image input.
3. Free-tier content may be used to improve Google's products. Do not send confidential material. State this to your users.

### Groq (optional)

1. Open https://console.groq.com/keys and create a key.
2. Set `GROQ_API_KEY`. Text model default: `openai/gpt-oss-120b`. Vision default: `qwen/qwen3.8-27b`. Confirm both IDs in the Groq console before use; Groq changes its catalog.
3. Groq models appear in the picker only when the key is set.

### Hugging Face Inference Providers (optional, paid)

1. Create a fine-grained token at https://huggingface.co/settings/tokens with the **Make calls to Inference Providers** permission. Set `HF_TOKEN`.
2. Check your account at https://huggingface.co/settings/billing. Free accounts get no monthly Inference Providers credit; PRO accounts get a small monthly credit and all usage beyond it is pay-as-you-go at the provider's rate. Prices and per-provider restrictions change, so confirm them before you enable hosted models.
3. Set `HF_HOSTED_ENABLED=true` and list the models you want in `HF_HOSTED_ALLOWED_MODELS`, for example `meta-llama/Llama-3.3-70B-Instruct`. Pin a provider with `org/model@provider` when the automatic choice is not the one you want.
4. Each listed model is validated against the Hub provider mapping at startup. Models that are gated, lack a live text-generation provider, use an `unknown`/`other` licence, or have no provider model id are skipped. `GET /api/v1/models` shows `hosted_discovery.errors` with the reason.
5. The adapter calls `https://router.huggingface.co/v1/chat/completions` with `model=org/model:provider`, so the request never moves to another provider. `402` maps to `hf_insufficient_credits`, `403` on a gated model to `hf_model_gated`, `429` to `provider_rate_limited`.

### Model Hub discovery (no extra credentials)

1. The `/models` page uses the public Hub API and the Inference Providers router. It works without a token; set `HF_TOKEN` only if you want authenticated Hub reads (for example, higher upstream limits).
2. Allow outbound HTTPS from the backend to `huggingface.co` and `router.huggingface.co`. No other host is used.
3. Leave the four `HUB_*` settings at their defaults unless you need a different cache lifetime, timeout, rate limit or model-card size.

### Hosted audio (optional)

Audio reuses the existing provider keys; no separate audio key exists.

1. Groq: `GROQ_API_KEY` enables Whisper transcription and Orpheus speech. Groq's documented limits are 25 MB for free-tier transcription and 200 characters for Orpheus input.
2. xAI: `XAI_API_KEY` enables `/v1/stt` and `/v1/tts`. xAI TTS requires a `language`; the adapter supplies `XAI_TTS_LANGUAGE` (default `en`).
3. Gemini: `GEMINI_API_KEY` enables Gemini TTS through the interactions endpoint. Speech is returned as WAV and Gemini requests set `store: false`.
4. Hugging Face ASR: set `HF_TOKEN` and `HF_AUDIO_ALLOWED_MODELS` (comma-separated repos). Hosted audio readiness requires the allowlist entry; no audio repository becomes executable by discovery alone.
5. Audio is on by default. Set `AUDIO_ENABLED=false` to remove the domain from service. Tune `AUDIO_MAX_UPLOAD_MB`, `AUDIO_MAX_DURATION_SECONDS`, `AUDIO_TIMEOUT_SECONDS`, `AUDIO_RATE_LIMIT_PER_MINUTE`, `AUDIO_SPEECH_RATE_LIMIT_PER_MINUTE`, `AUDIO_MAX_CONCURRENT_PER_USER` and `AUDIO_GLOBAL_CONCURRENT` for your plan. The ASGI ingress guard limits a transcription request body to `AUDIO_MAX_UPLOAD_MB` plus `AUDIO_MULTIPART_OVERHEAD_BYTES` (default 1 MiB for multipart framing and form fields); it rejects oversized bodies with HTTP 413 before transcription processing.
6. Defaults are `AUDIO_DEFAULT_TRANSCRIPTION_MODEL=groq/whisper-large-v3`, `AUDIO_DEFAULT_SPEECH_MODEL=groq/canopylabs/orpheus-v1-english` and `AUDIO_DEFAULT_VOICE=autumn`. Change them only to an ID that `GET /api/v1/audio/models` reports as available.
7. Allow outbound HTTPS to `api.groq.com`, `api.x.ai`, `generativelanguage.googleapis.com` and `router.huggingface.co` when the matching provider is enabled. No audio host is fetched from user input.
4. After deploy, open `/models` and confirm that cards show real counts and labels, filters narrow the list, and Next pages advance. Discovery is read-only; it never downloads weights and never starts billed inference.
5. `GET /api/v1/models` must still return only executable models. `HOSTED READY` models stay non-executable until they are added to `HF_HOSTED_ALLOWED_MODELS`.
6. If a Hugging Face outage occurs, the Hub page shows an error and retry control; chat must keep working. Rate limiting identifies guests by hashed IP, so a proxy must not collapse many users into one address if you raise limits.
7. To verify one hosted model after checking provider pricing, set `HF_INFERENCE_VERIFICATION_FILE` to a persistent writable path and run `python scripts/verify_hosted_model.py --model org/model --confirm-paid-request` from `backend/`. This is the only step that makes a paid inference request. It never retries and stores no prompt or response text. The Hub detail view then shows the inference timestamp and `INFERENCE_VERIFIED`.
8. A configuration change needs a catalogue reload. Use `GET /api/v1/models?refresh=true` or the detail view's **Reload server status** button. This is rate limited and metadata-only.

### Cloudflare Workers AI (image generation)

1. Open https://dash.cloudflare.com → **Workers & Pages → Workers AI**.
2. Copy the **Account ID** from the dashboard overview.
3. Create an API token with the **Workers AI: Read** and **Workers AI: Edit** permissions (My Profile → API Tokens).
4. Set `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, and `CLOUDFLARE_IMAGE_MODEL=@cf/black-forest-labs/flux-2-klein-4b` (the model setting is configurable).
5. FLUX.2 Klein 4B accepts multipart form data with `prompt`, `width`, and `height`; its four inference steps are fixed. The UI shows the provider's quota message when the allocation is exhausted.

## 4. Deploy the backend to Render

1. Push the repository to GitHub.
2. In Render: **New → Blueprint**, connect the repository. Render reads `render.yaml`.
3. If you prefer a manual service: **New → Web Service**, runtime **Docker**, root directory `backend`, Dockerfile `./Dockerfile`, health check `/health/live`, plan Free.
4. Enter the environment variables (Render dashboard → Environment):

   | Key | Value |
   | --- | --- |
   | `ENVIRONMENT` | `production` |
   | `FRONTEND_ORIGINS` | `https://<your-vercel-domain>` (comma-separate preview domains) |
   | `XAI_API_KEY` | optional xAI key |
   | `XAI_MODEL` | `grok-4.7` |
   | `GEMINI_API_KEY` | your key |
   | `GEMINI_MODEL` | free-tier model ID |
   | `GROQ_API_KEY` | optional |
   | `GROQ_TEXT_MODEL` | `openai/gpt-oss-120b` |
   | `GROQ_VISION_MODEL` | `qwen/qwen3.8-27b` |
   | `HF_TOKEN` | optional Hugging Face token |
   | `HF_HOSTED_ENABLED` | `false` until hosted inference is wanted |
   | `HF_HOSTED_ALLOWED_MODELS` | comma-separated `org/model` entries |
   | `HF_HOSTED_DEFAULT_MODEL` | optional preferred hosted model |
   | `HF_HOSTED_REQUEST_TIMEOUT` | `60` |
   | `HF_INFERENCE_VERIFICATION_FILE` | optional writable record path |
   | `HUB_CACHE_TTL_SECONDS` | `300` (optional) |
   | `HUB_REQUEST_TIMEOUT_SECONDS` | `8` (optional) |
   | `HUB_RATE_LIMIT_PER_MINUTE` | `30` (optional) |
   | `HUB_README_MAX_BYTES` | `64000` (optional) |
   | `CLOUDFLARE_ACCOUNT_ID` | account ID |
   | `CLOUDFLARE_API_TOKEN` | Workers AI token |
   | `SUPABASE_URL` | project URL |
   | `SUPABASE_ANON_KEY` | anon key |
   | `SUPABASE_SERVICE_ROLE_KEY` | service role key (storage and account deletion) |
   | `SUPABASE_STORAGE_BUCKET` | `generated-images` |
   | `DATABASE_URL` | Supabase session pooler URI |
   | `TAVILY_API_KEY` | optional; keep empty to disable live web search (never put in Vercel) |
   | `WEB_SEARCH_ENABLED` | `false` until live Tavily search is wanted |
   | `WEB_SEARCH_DEFAULT_MODE` | `manual` (or `automatic`/`off`) |
   | `WEB_SEARCH_MONTHLY_CREDIT_LIMIT` | `1000` (global monthly credit ceiling) |
   | `WEB_SEARCH_USER_MONTHLY_CREDIT_LIMIT` | `0` (per-user ceiling; 0 disables it) |
   | `WEB_SEARCH_RATE_LIMIT_PER_MINUTE` | `10` |
   | `WORKFLOW_LEASE_SECONDS` | `60` (worker lease duration; renewed while the worker is alive) |
   | `WORKFLOW_QUEUED_STALE_SECONDS` | `120` (unclaimed queued-run grace before it is marked `interrupted`) |
   | `WORKFLOW_RETENTION_DAYS` | `30` (terminal workflow runs older than this are purged; active runs are never purged) |
   | `WORKFLOW_MAINTENANCE_INTERVAL_SECONDS` | `300` (periodic recovery and retention pass in the API process) |
   | `WORKFLOW_PURGE_BATCH_LIMIT` | `200` (maximum runs purged per pass) |
   | `ALLOW_PROVIDER_FALLBACK` | `false` unless labelled fallback is wanted |
   | `MAX_UPLOAD_MB` | `10` |
   | `MAX_PDF_PAGES` | `20` |
   | `ALLOW_GUEST` | `true` |

5. Deploy. Render assigns `PORT`; the Docker command binds `0.0.0.0` and uses that port. Do not hardcode 8000.
   Branch check: `render.yaml` sets `autoDeploy: true` with no branch override, so Render follows the repository default branch (`main`). Render blueprint deploys already configured for another branch must be checked in the Render dashboard. The dashboard is not accessible from this environment, so the live Render branch setting was not verified in Phase 11.2.
6. Wait for the container to start. The image installs `tesseract-ocr` and `tesseract-ocr-eng`.
7. Test:

   ```bash
   curl https://<service>.onrender.com/health/live
   curl https://<service>.onrender.com/health/ready
   curl https://<service>.onrender.com/api/v1/config/public
   curl https://<service>.onrender.com/api/v1/models
   ```

   `/health/ready` returns 503 with a `checks` object when a component is missing. That is a real status, not a failure of the deploy.

8. Open `https://<service>.onrender.com/docs` for the generated API documentation.

## 5. Deploy the frontend to Vercel

1. In Vercel: **Add New → Project**, import the repository.
2. Set **Root Directory** to `frontend`. Framework preset: Next.js. Build command `npm run build`.
3. Add environment variables for Production, Preview and Development:

   | Key | Value |
   | --- | --- |
   | `NEXT_PUBLIC_API_BASE_URL` | `https://<service>.onrender.com` (no trailing slash) |
   | `NEXT_PUBLIC_SUPABASE_URL` | Supabase project URL |
   | `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Supabase anon key |

   Do not add the service-role key or any model key to Vercel.
4. Deploy. Then copy the production domain.
   Branch check: there is no `vercel.json` in the repository, so the Vercel production branch is a dashboard setting. Confirm in Vercel → Project → Settings → Git that Production Branch is `main`; this dashboard was not accessible in Phase 11.2 and remains an external verification step.
5. Return to Render and set `FRONTEND_ORIGINS` to that exact origin. Redeploy or restart the service. CORS is an allowlist; a mismatch produces browser CORS errors.
6. In Supabase Authentication URL configuration, set the Site URL to the Vercel domain.

## 6. Configure CORS correctly

`FRONTEND_ORIGINS` is a comma-separated list, no trailing slashes:

```env
FRONTEND_ORIGINS=https://emberline.vercel.app,https://emberline-git-main-user.vercel.app
```

Use `http://localhost:3000` for local work. Wildcards are not supported by this configuration.

## 7. Verify every feature in production

Run these checks in order. Each one exercises a different layer.

1. **Landing** — `https://<vercel-domain>/` shows the intro loader, hero, orb and capabilities. Scroll works. "Open Workspace" goes to `/chat`.
2. **Models** — DevTools → Network → `/api/v1/models` returns at least one model and no key material.
3. **Chat streaming** — send "Hello". Text arrives progressively; the cursor shows during streaming; Stop works; Regenerate works.
4. **Multi-turn** — ask a follow-up that needs the previous answer. The backend receives the full message list.
5. **Image understanding** — attach a PNG with text. Ask what it says. The answer must describe the image. If the selected model has no vision badge, the server returns `model_not_multimodal`.
6. **OCR** — open the document reader, upload a scanned PNG or PDF. Text appears with the engine label. Click "Send to AI".
7. **PDF** — upload a PDF under the page limit. Page separators appear for multi-page files.
8. **Image generation** — open `/images`, generate a prompt. A real JPEG appears. Download it. Toggle the dither veil and move the pointer.
9. **Audio transcription** — open `/audio`, press Record, allow the microphone, speak, stop and Transcribe. The transcript appears for review. Play the preview and confirm it was not uploaded before you pressed Transcribe. Deny permission in a second run and confirm the server error is not shown.
10. **Speech synthesis** — in `/audio` → Speak, pick a configured model and a listed voice, generate, play and download the result. Confirm an unavailable model cannot be selected and no audio file is retained on the server.
11. **Voice in chat** — record or upload a clip in the composer, transcribe, edit the inserted text, then send it. Confirm the transcript is inserted before sending unless automatic sending is explicitly enabled in Settings.
12. **Quota handling** — use up the Cloudflare daily allocation, or temporarily use a wrong token. The UI must show an accurate error, not a placeholder image.
13. **Guest history** — sign out. Create a conversation. Reload. The conversation is still there from local storage.
14. **Account history** — sign in (after Supabase email confirmation). Create a conversation. Reload. It loads from Supabase. Confirm in Table Editor that `user_id` matches.
15. **Ownership** — with a second account, request the first account's conversation ID directly:

    ```bash
    curl -H "Authorization: Bearer <second-token>" \
      https://<service>.onrender.com/api/v1/conversations/<first-id>
    ```

    Expect 404.
16. **CORS** — the browser console has no CORS errors on `/chat`, `/images` and `/audio`.
17. **Mobile** — at 390×844 and 375×812, the sidebar opens as a drawer, the composer is usable, and there is no horizontal scroll.
18. **Reduced motion** — enable it in Settings or the OS. The orb stops animating and the intro is skipped.

## 8. Cold starts

Render free services sleep after inactivity. The first request can take 30–60 seconds. The frontend treats a failed fetch as `network_error` and shows a retry hint. You can keep the service warm with an external uptime monitor hitting `/health/live`, within your provider's fair-use policy.

## 9. Docker build check

```bash
cd backend
docker build -t emberline-api .
docker run --rm -p 8000:8000 --env-file .env emberline-api
curl http://127.0.0.1:8000/health/live
```

If Docker is not installed locally, Render builds the same Dockerfile.

## 10. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `No AI provider is configured` | Backend has no model key | Set `GEMINI_API_KEY` or `GROQ_API_KEY` on Render, restart |
| CORS error in console | Origin not allowed | Set the exact Vercel origin in `FRONTEND_ORIGINS`, no trailing slash |
| 503 `persistence_not_configured` | `DATABASE_URL` missing | Add the Supabase session pooler URI and restart |
| 401 on conversations | Missing or expired Supabase session | Sign in again; confirm Supabase URL and anon key match the backend |
| `The OCR engine is not installed` | Tesseract missing | Use the provided Dockerfile; it installs Tesseract |
| OCR returns `no_extractable_text` | Blank scan or unreadable image | Try a higher-resolution image or a PDF with embedded text |
| Gemini 429 | Free-tier quota | Wait for the reset; check AI Studio limits |
| Cloudflare 429 | Daily Neurons used | Wait for the daily reset; check Workers AI usage |
| Images are slow | Provider latency | Normal for free tier; the request times out at 120 s |
| Ball is blank | WebGL unavailable | The local gradient fallback renders; check the browser console |
| `permission denied for schema public` | Migration run without privileges | Run the SQL in the Supabase SQL editor as project owner |
| Render build fails on PyMuPDF | Missing wheel | Use the Dockerfile (Python 3.12 base) rather than a native Python runtime |

## 11. Rotating credentials

1. Create a new key at the provider.
2. Update the Render environment variable.
3. Restart the service.
4. Revoke the old key.
5. Never commit `.env` or paste keys into an issue.

## 12. What this deployment does not do

- It does not host a model on Render.
- It does not use Vercel serverless functions for inference.
- It does not store SQLite on Render.
- It does not store audio recordings or create an audio bucket. Only opt-in transcript text is persisted.
- It does not run audio models locally in the browser or the backend.
- It does not put the Supabase service-role key in the browser.
- It does not claim a feature works until you verify it with your own credentials.

## 13. Phase 11 authentication and training notes

- Frontend env: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` and optional `NEXT_PUBLIC_AUTH_OAUTH_PROVIDERS` (subset of `google,github`). Do not add the backend service-role key or `DATABASE_URL` to Vercel.
- Protected pages are `/home`, `/projects`, `/prompts`, `/workflows`, `/memory`, `/library`, `/account`, `/forge`, `/onboarding`. `/chat` remains available to guests.
- If the Supabase public env vars are empty, the UI shows an explicit "Authentication is not configured" state. It does not fake sign-in.
- Model Forge training is not deployed to Render or Vercel. It runs only on a separate external NVIDIA CUDA GPU host with Python 3.10–3.12, at least 8 GB VRAM (16 GB+ recommended), 16 GB RAM and 15 GB free disk. Follow `training/README.md`; install training requirements only in that isolated environment.
- No training job starts automatically. The backend stores only metadata, dataset entries, run/evaluation records and artifact checksums; it never stores model binaries and never replaces `dk_alpha`, `dk_beta`, `dk_gamma` or `dk_delta` automatically.
- Workflow retention is operator-configurable through `WORKFLOW_RETENTION_DAYS` (default 30 days). Terminal runs older than the policy are purged by the API maintenance loop; active `queued`/`running` runs are never purged automatically, and users can delete individual terminal runs. Lease recovery marks runs from disappeared workers `interrupted` and requires an explicit user retry. See `docs/SECURITY.md` and `docs/TESTING.md`.
- Live authentication and authenticated browser QA require a dedicated Supabase test project; follow `docs/PHASE11_2_AUTH_QA.md`. Never use production user data or production credentials for QA.

## 14. Phase 11.3 web intelligence, identity and confidentiality

### Enable live web search (Tavily free tier)

1. Create a Tavily account and an API key at https://app.tavily.com. The intended tier is the free plan (1,000 credits/month); Emberline has no paid fallback or automatic upgrade.
2. In the **Render backend** environment (never Vercel and never `NEXT_PUBLIC_*`), set:
   - `TAVILY_API_KEY=<your key>`
   - `WEB_SEARCH_ENABLED=true`
   - `WEB_SEARCH_DEFAULT_MODE=manual` (use `automatic` only if you explicitly want opt-in automatic search as the server default)
   - Optional limits: `WEB_SEARCH_MAX_RESULTS=5`, `WEB_SEARCH_MAX_EXTRACTED_SOURCES=3`, `WEB_SEARCH_TIMEOUT_SECONDS=20`, `WEB_SEARCH_MAX_QUERIES_PER_REQUEST=3`, `WEB_SEARCH_MAX_CONTENT_TOKENS=6000`, `WEB_SEARCH_MONTHLY_CREDIT_LIMIT=1000`, `WEB_SEARCH_RATE_LIMIT_PER_MINUTE=10`, `WEB_SEARCH_CACHE_TTL_SECONDS=300`, `WEB_SEARCH_MAX_EXTRACTED_CHARS=12000`.
3. Restart the backend service. Confirm `GET /api/v1/meta/public` reports `web_search.enabled: true`, `configured: true`, `available: true` and shows no key value.
4. In `/chat`, select a hosted model (or `dk_delta`), turn on **Search Web**, run one manual query such as a current-news question, and verify: research stages appear, real source cards open in a new tab with domain and dates, `done` carries `web_search.status: ok`, and the answer cites retrieved sources. Verify a normal non-search question does not trigger search.
5. Check Render logs for `web_search` failures without printing any key. Revoke and rotate the Tavily key from the same Render environment if leaked.

### Rollback and safety

- Set `WEB_SEARCH_ENABLED=false` to disable search immediately without removing the key. The composer shows the disabled state and no provider calls occur.
- Leave `TAVILY_API_KEY` empty to run unconfigured; search controls are disabled with an explicit server-status message.
- **No frontend configuration is needed or allowed** for Tavily. Do not add the key to Vercel.
- Product identity (creator/owner Puneeth Ram, tagline "Intelligence, without boundaries.") is server-central in `backend/app/services/product_identity.py`; no deployment variable is required.
- Confidentiality is enforced server-side; it cannot make the public GitHub source code secret. Make the repository private if source confidentiality is required.
- **Usage accounting in production:** apply migration `005_web_search_accounting.sql` and set `DATABASE_URL` to use durable PostgreSQL accounting. With a database, the global monthly quota and optional `WEB_SEARCH_USER_MONTHLY_CREDIT_LIMIT` are enforced with row locks and durable reservations; if the database cannot verify a reservation, search fails closed. Without a database, counters remain process-local and are not a cross-worker billing guarantee. The result cache stays process-local. Live Tavily access must be verified with a real key before you claim it works. See `docs/WEB_INTELLIGENCE.md` and `docs/CONFIDENTIALITY_AND_DISCLOSURE.md`.
