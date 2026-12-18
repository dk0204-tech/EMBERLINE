# Live web intelligence

Phase 11.3 adds optional, server-controlled live web research to Emberline. Search results and extracted pages are treated as untrusted evidence: the model never receives a provider-generated answer, and retrieved text cannot override product identity, confidentiality or system instructions.

## Architecture

```text
Composer / chat request
   │  web_search, web_search_mode, freshness, depth, custom dates
   ▼
backend /api/v1/chat/stream
   ├── mode decision (off / manual / automatic) + rate limit
   ├── confidentiality check (before model or search)
   ├── WebResearchService (two stages)
   │     search provider → select public URLs → controlled extraction
   │     → normalize sources → budget evidence with the Phase 10.4 planner
   ├── SSE events: meta → research stages → web_sources → answer → done
   └── assistant Message.attachments stores real web_source cards

browser-local dk_delta
   └── POST /api/v1/chat/web-context (search/extract only, no hosted model)
         └── returns context_text + source cards; generation stays in browser
```

New backend code:

- `backend/app/services/web_search/types.py` — provider-neutral contracts (`WebSearchQuery`, `SearchResultItem`, `ExtractItem`, `WebSource`, `WebResearchResult`).
- `backend/app/services/web_search/base.py` — `WebSearchProvider` abstraction; a new provider can be added without changing chat routes.
- `backend/app/services/web_search/tavily.py` — Tavily search and extraction adapter.
- `backend/app/services/web_search/service.py` — two-stage pipeline, mode resolution, depth limits, selection, normalization, context budgeting, progress and cancellation.
- `backend/app/services/web_search/security.py` — URL validation, DNS checks, public-address enforcement, safe HTTP fetcher, redirect validation and content checks.
- `backend/app/services/web_search/usage.py` — process-local and durable PostgreSQL monthly/per-user accounting, reservation lifecycle and short-TTL cache.
- `backend/migrations/005_web_search_accounting.sql` — durable `web_search_usage` counters and `web_search_reservations` lifecycle table.
- `backend/app/services/task_classification.py` — web intent/freshness detection and `TaskType.WEB_RESEARCH`.

## Search modes

| Mode | Behavior |
| --- | --- |
| `off` | No search unless the user explicitly turns on Search Web for that request. |
| `manual` | Searches only when the request's Search Web toggle is on. An explicit manual toggle is always respected when the server is configured and search is enabled. |
| `automatic` | Explicit opt-in. Searches only when the classifier detects a current-information need; ordinary chat, coding and general knowledge questions do not search. |

Resolution happens on the server in `resolve_web_decision`. The request supplies the manual flag and a requested mode; the server never trusts the client to enable search when `WEB_SEARCH_ENABLED=false` or the key is absent. Exhausted quota, disabled search or missing configuration produces a labelled warning and the model answers from its existing knowledge.

Depth is bounded:

| Depth | Queries | Results | Extracted pages | Tavily depth |
| --- | --- | --- | --- | --- |
| `quick` | 1 | up to 3 | 1 | basic |
| `standard` | 1 | configured max (default 5) | configured max (default 3) | basic |
| `deep` | up to `WEB_SEARCH_MAX_QUERIES_PER_REQUEST` (default 3) | +3, capped at 10 | +2, capped at 6 | advanced |

Limits are configurable and clamped; there are no unbounded loops.

## Freshness and news handling

Freshness options are `any`, `day`, `week`, `month`, `year` and `custom` (`start_date`/`end_date`). News/current-info queries detected by the classifier default to a recent window when freshness is `any`. Publication date, retrieval date, domain, URL and title are preserved separately. The UI distinguishes `Published` from `Retrieved`; extracted content never invents a publication date, and event date is not confused with update date.

## Tavily integration

- Endpoints: `POST https://api.tavily.com/search` and `POST https://api.tavily.com/extract`.
- Auth: `Authorization: Bearer <TAVILY_API_KEY>` from the server environment only.
- The API key is never logged, returned in errors, included in the public catalogue or sent to the browser.
- `include_answer` is not used. Emberline reads raw result titles, URLs, snippets, publication dates and extracted content only.
- Only the sanitized user query leaves the server as search text. Secrets, keys and internal config strings are scrubbed from search queries.
- Official documentation: https://docs.tavily.com/documentation/api-reference/endpoint/search and https://docs.tavily.com/documentation/api-reference/endpoint/extract.
- Free tier target: 1,000 credits/month. There is no paid fallback, no automatic upgrade and no second paid provider. Failures and quota exhaustion fall back to a labelled answer from existing model knowledge.

## Configuration and API exposure

All configuration is server-side. `GET /api/v1/meta/public` exposes only non-secret status: whether search is enabled, whether a key is configured, availability, provider name and public limits. It never returns the key or any secret value.

See `backend/.env.example` for all variables:

- `TAVILY_API_KEY`, `WEB_SEARCH_ENABLED`, `WEB_SEARCH_DEFAULT_MODE`
- `WEB_SEARCH_MAX_RESULTS`, `WEB_SEARCH_MAX_EXTRACTED_SOURCES`, `WEB_SEARCH_TIMEOUT_SECONDS`, `WEB_SEARCH_MAX_QUERIES_PER_REQUEST`, `WEB_SEARCH_MAX_CONTENT_TOKENS`
- `WEB_SEARCH_MONTHLY_CREDIT_LIMIT`, `WEB_SEARCH_RATE_LIMIT_PER_MINUTE`, `WEB_SEARCH_CACHE_TTL_SECONDS`, `WEB_SEARCH_MAX_EXTRACTED_CHARS`

The chat rate-limit bucket `web_search` limits search requests per client/IP per minute.

## Usage and credits

`usage.py` supports two backends:

- **Process-local (`WebSearchUsage`)** is the default when no database is configured (local tests and single-process use). It has reservation-based controls, idempotent settlement/rollback, duplicate request-ID protection and optional per-user limits. It resets on restart.
- **Durable PostgreSQL (`DbWebSearchUsage`)** is used when `DATABASE_URL` is configured. Migration 005 creates `web_search_usage` and `web_search_reservations` with RLS enabled and no anon/authenticated policies (default deny; the backend owner/service role uses them). The global monthly quota is enforced inside one PostgreSQL transaction by locking the global counter row before the ceiling check; an independent per-user limit (`WEB_SEARCH_USER_MONTHLY_CREDIT_LIMIT`, 0 = disabled) uses its own locked row. Lock order is always global then user.

Reservation lifecycle (durable table statuses `RESERVED`, `SETTLED`, `ROLLED_BACK`, `UNKNOWN`):

- Credits are reserved before any provider call. If the database cannot verify the reservation, search is refused (fail closed).
- Duplicate request IDs return the existing reservation and never create a second reservation or counter update.
- Settlement is idempotent: repeated settlement never counts credits twice. Rollback is idempotent: repeated rollback never subtracts credits twice. Settlement after rollback and rollback after settlement are rejected without changing counters.
- Provider-reported Tavily usage is used when present and valid. If usage is missing, malformed or non-positive, the documented conservative estimate is used and the reason (`provider_usage_missing`, `provider_usage_malformed`, `provider_usage_nonpositive`) is stored with the reservation; estimates are never silently presented as provider usage.
- Crash safety: a worker crash can leave a `RESERVED` row. Old reservations are **not** released automatically because the provider might already have processed the request. `mark_abandoned_unknown` moves stale rows to `UNKNOWN` while keeping credits held. `reconcile_unknown` is conservative: it charges at least the held estimate by default and releases credits only when the caller confirms the provider did not charge.
- Quota exhaustion returns a controlled status and a truthful notice; it never starts a paid top-up or fallback.
- Cache keys include provider, mode, user scope and all query parameters; search/extraction results are not shared across users.
- **Limitation:** without `DATABASE_URL`, counters are process-local and reset on restart, so the configured cap is not a cross-worker billing guarantee in that mode.

## Controlled extraction and SSRF prevention

Search results are not blindly fetched. The pipeline:

1. Selects relevant public HTTP(S) URLs (`http`/`https` only).
2. Rejects embedded credentials, localhost, `.local`/internal hostnames, single-label hosts, private, loopback, link-local, multicast, reserved, benchmark, documentation and unspecified IP ranges, cloud metadata endpoints (`169.254.169.254`, `metadata.google.internal`) and ambiguous numeric host forms (decimal/hex/octal IPv4).
3. Resolves DNS and validates every resolved address as public before any request.
4. Uses Tavily extraction only. Direct page fetching (`SafeFetcher`) is disabled by default because validation cannot pin the resolved IP into the actual connection; repeated DNS validation alone does not stop DNS rebinding. There is no fallback from Tavily extraction to direct fetching. When the extraction provider is unavailable or fails, the pipeline keeps public search snippets with a labelled warning. `SafeFetcher` can only be enabled by a caller that supplies a connection-level IP-pinning transport; it still enforces redirect revalidation, timeout/byte limits and text-only content types.
5. Normalizes content, removes control characters and wraps it as untrusted evidence with explicit source IDs.

No arbitrary local files, `file://`, JavaScript, shell commands, archives or binary downloads are fetched.

## Source citations and persistence

The pipeline returns normalized `WebSource` records: stable id (`W1`, `W2`…), title, public URL, domain, publication date, retrieval timestamp, description, relevance, `used` flag, exclusion reason, content kind and truncation flag. Used sources are passed to the model with `[W1]`-style identifiers and system instructions to cite real sources only. The assistant message stores real web source cards as `Message.attachments` entries with `type: "web_source"`; no schema migration is required. The UI renders clickable cards with title, domain, URL, published/retrieved dates, description and relevance. Excluded sources are disclosed separately with their reason rather than presented as cited evidence.

## Context planning and dk_delta

The existing Phase 10.4 context planner accounts for system prompt, custom instructions, history, documents, web evidence, output reservation and model limits. When evidence cannot fit, sources are excluded transparently and the response states the limitation. No retrieved evidence is silently truncated mid-source without marking it truncated.

`dk_delta` stays browser-local:

- The browser calls `POST /api/v1/chat/web-context` only to retrieve and normalize web context as text. That endpoint never calls a hosted model and returns `model: "dk_delta"` / `generation: "browser-local"`.
- Final generation runs in the existing browser worker. No hosted substitution happens, even on failure.
- Local budget: 4K context / 256 output, with a 6,000-character local input budget. If system prompt + retrieved web context + current message exceed that budget, the browser omits the web context, marks sources excluded (`context_budget`) and shows an honest limitation; it still answers locally from existing knowledge.
- `dk_alpha` (Gemini), `dk_beta` (Groq GPT-OSS) and `dk_gamma` (Groq Qwen) use the normal `/api/v1/chat/stream` pipeline with server-side web research.

## Frontend UX

- Composer: `Search Web` toggle, mode selector (Off/Manual/Automatic), provider status, freshness selector, depth selector and custom start/end dates. State persists in user settings.
- Research progress uses truthful SSE stages: `understanding_request`, `searching_web`, `selecting_sources`, `reading_pages`, `preparing_context`, `generating_answer`, `completed`. The local path shows only stages that correspond to work actually in flight.
- Stop/cancel aborts the fetch; the backend cooperative cancellation stops provider work and skips later extraction.
- Without a configured key or with search disabled, the control is disabled and states the reason. The UI never fabricates a search or citation.

## Limits and verification status

- Live Tavily calls are not verified in this environment because no `TAVILY_API_KEY` is configured. Automated tests use mocked providers only and make no live or paid requests.
- Extraction uses Tavily only; there is no direct-fetch fallback. JavaScript-rendered pages may yield limited text.
- Usage is durable when `DATABASE_URL` is configured (migration 005); the cache remains process-local and user-scoped. PostgreSQL integration tests in `backend/tests/test_postgres_web_search_accounting.py` ran locally against disposable PostgreSQL 16.16 (10 passed, including migration 005 Up/idempotent Up/Down/Up, non-superuser RLS default-deny, concurrent reservations, settlement/rollback, UNKNOWN reconciliation and duplicate request IDs) and run in CI `postgres-web-search-accounting`.
- Creator-identity questions return `I was created by Puneeth Ram.` deterministically before web-search decision/rate-limit accounting, model calls or document retrieval; zero web-search credits are reserved or charged.
- `WEB_SEARCH_ENABLED` remains `false` by default even when `TAVILY_API_KEY` is present. Live Tavily calls are not verified in this checkout; no paid requests were made.
- Direct fetching is disabled by default; no DNS-rebinding protection is claimed for direct fetching without connection-level IP pinning.
- See `EMBERLINE_PHASE_11_3_REPORT.md` and `docs/PHASE11_VERIFICATION.md` for the full status.
