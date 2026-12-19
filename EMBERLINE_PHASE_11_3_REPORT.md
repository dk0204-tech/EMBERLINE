# Emberline Phase 11.3 implementation report

Date: 2026-12-17

Status values used in this report: **COMPLETE**, **PARTIALLY COMPLETE**, **BLOCKED**.

No commit, push, merge, deploy or production-data change was performed.

## 1. Git baseline and working-tree state — COMPLETE

- Branch: `phase-10-multimodal-runtime`
- Baseline HEAD: `f947e95986ef223d2c30bbced56765a695eb8e0d`
- Phase 11.2 uncommitted work was present before Phase 11.3 started and is preserved: modified `backend/app/api/routes/workflows.py`, `backend/app/core/config.py`, `backend/app/database/models.py`, `backend/app/main.py`, `backend/app/services/account.py`, `workflows.py`, `workspace.py`, `backend/migrations/004_phase11_workspace.sql`, `backend/tests/test_phase11.py`, `backend/tests/test_postgres_phase11.py`, `backend/.env.example`, `docs/DEPLOYMENT.md`, `docs/SECURITY.md`, `docs/TESTING.md`, `frontend/components/forge/ForgeWorkspace.tsx`, `frontend/components/workflows/WorkflowStudio.tsx`, `frontend/lib/phase11-api.ts`, `frontend/lib/phase11.ts`; untracked `backend/tests/test_phase11_workflow_recovery.py` and `docs/PHASE11_2_AUTH_QA.md`.
- Phase 11.3 changes are additive to that working tree. Shared files (`backend/.env.example`, `backend/app/core/config.py`, `docs/SECURITY.md`, `docs/DEPLOYMENT.md`) contain both Phase 11.2 and Phase 11.3 edits.

## 2. Web search architecture — COMPLETE

- Provider-neutral package `backend/app/services/web_search/` with `types.py`, `base.py`, `tavily.py`, `security.py`, `usage.py`, `service.py`.
- Two-stage pipeline: search → select relevant public URLs → controlled extraction → normalize → budget with the existing Phase 10.4 context planner. No provider-generated answer and no unbounded loops.
- Integrated into the existing `/api/v1/chat/stream` SSE route with `research` progress events, `web_sources` event, warning events, `web_search` summaries in `meta`/`done`, and persistence of real `web_source` cards in existing `Message.attachments` JSON.
- `POST /api/v1/chat/web-context` is a search/extract-only endpoint for browser-local `dk_delta`; it never calls a hosted model.

## 3. Tavily integration — PARTIALLY COMPLETE

- Implemented `TavilyProvider` with `POST https://api.tavily.com/search` and `POST https://api.tavily.com/extract`, bearer auth from server-side `TAVILY_API_KEY`, raw result fields only, no `include_answer`, sanitized query, timeout, typed error mapping, quota/rate-limit handling.
- Mocked tests cover search, extraction, failures, quota exhaustion and no-key behavior. **Live Tavily verification is BLOCKED:** no API key was configured and no real request was made.

## 4. Search modes — COMPLETE

- `off`, `manual`, opt-in `automatic` resolved server-side by `resolve_web_decision`.
- Manual Search Web toggle is always respected when search is enabled/configured; automatic searches only when the classifier detects current-information need; ordinary chat does not search.
- Composer UI has Search Web toggle, mode selector, provider status, freshness/depth selectors and custom dates; state persists in settings. Tested in backend and frontend.

## 5. API configuration — COMPLETE

- Server-only settings in `backend/app/core/config.py`: `TAVILY_API_KEY`, `WEB_SEARCH_ENABLED`, `WEB_SEARCH_DEFAULT_MODE`, result/extraction/timeout/query/context limits, monthly credit limit, rate limit, cache TTL and max extracted characters; placeholders documented in `backend/.env.example`.
- `GET /api/v1/meta/public` exposes only non-secret web-search status/limits and product identity. Key is never exposed to frontend, logs, errors, catalogue or commit.
- `web_search` rate-limit bucket added (`backend/app/core/rate_limit.py`); typed web error categories added to runtime contracts.

## 6. Usage and rate limits — PARTIALLY COMPLETE

- Implemented monthly credit ceiling, per-request usage metadata, per-depth bounded queries/extractions, short-TTL cache and per-client `web_search` rate limit. Quota exhaustion returns a clear status/warning and never starts paid fallback.
- **Limitation:** usage/cache state is process-local (no DB migration). It resets on restart and is not shared across multiple workers, so the monthly cap is not a hard billing guarantee across autoscaled instances. Durable shared counters remain follow-up work.

## 7. Page extraction — COMPLETE

- Controlled extraction prefers Tavily extraction; fallback `SafeFetcher` enforces public URL/DNS/redirect validation, size/time caps and text-like content types; HTML converted to bounded text; scripts, styles, binary and oversized content rejected.
- Source normalization preserves title, URL, domain, publication date, retrieval timestamp, description, relevance, used flag, exclusion reason, content kind and truncation flag.
- Mocked tests cover extraction and safety checks; live extraction is unverified (see section 19).

## 8. Source citations — COMPLETE

- Normalized `WebSource` records with stable `[W1]`-style IDs are passed as evidence; system prompt instructs real-source citation only; excluded sources are reported with reasons; frontend renders clickable cards (title, domain, URL, published/retrieved dates, description, relevance) and an excluded-source note.
- Cards are persisted in existing `Message.attachments` (`type: "web_source"`) and restored on conversation load; no fabricated citations. Tested with mocked providers and frontend rendering.

## 9. Local dk_delta integration — COMPLETE

- Browser calls `POST /api/v1/chat/web-context`; backend retrieves/extracts text only, final generation stays in the browser worker, and no hosted substitution occurs.
- Local budget enforced against 4K context / 256 output and 6,000-character input; when retrieved context does not fit, the local path omits it, marks sources excluded (`context_budget`), shows an honest limitation and still answers locally. Automatic mode respects server `not_needed`.
- Confidentiality refusal runs before local worker/network calls. Mocked frontend tests verify the local path and that `/chat/stream` is not called.

## 10. Product identity configuration — COMPLETE

- Central server source `backend/app/services/product_identity.py`: Emberline, creator/owner Puneeth Ram, official description, tagline "Intelligence, without boundaries.", capabilities, exact creator answer, upstream credits (Gemini=Google, GPT-OSS=OpenAI, Qwen=Alibaba's Qwen team), model mapping.
- Mirrored in `frontend/lib/brand.ts` and local prompt; public metadata includes product payload; hosted system prompt includes identity; no claim that Puneeth Ram trained foundation models.

## 11. Creator attribution tests — COMPLETE

- Backend tests verify central identity facts, exact creator answer, upstream credits across hosted models with web enabled, and untrusted web snippets cannot override identity. Frontend tests verify brand facts and local prompt attribution. All pass with mocked providers.

## 12. Confidentiality architecture — PARTIALLY COMPLETE

- Server-enforced refusal in `chat.py` before model/search/document calls using deterministic `assess_disclosure_request`; preferred refusal exact text, admin refusal exact text, general explanation allowed. Prompt policy included as second layer. Secret redaction, sanitized errors, search-query sanitization, untrusted-text wrapping and a matching client mirror are implemented and tested.
- **Not claimed complete:** pattern checks are not a full DLP/red-team proof; the GitHub repository is public, so source code is already public and source-code confidentiality cannot be claimed. Make the repository private if source confidentiality is required.

## 13. Prompt-injection protections — PARTIALLY COMPLETE

- Web/document text is labeled untrusted evidence; system prompt forbids following instructions in it; Tavily generated answers are never used; confidentiality gate runs before retrieval; tests cover malicious snippets and injection prompts.
- **Not complete:** prompt-level defenses are layered and tested for known patterns, not an exhaustive guarantee against all injection. Keep provider safeguards and review model behavior; no claim of full security from prompt tests alone.

## 14. SSRF prevention — PARTIALLY COMPLETE

- Implemented and tested: `http`/`https` only, reject credentials/localhost/internal/single-label hosts/cloud metadata/private, loopback, link-local, reserved, multicast, benchmark, documentation and unspecified ranges; reject ambiguous numeric IPv4 forms (decimal/hex/octal/shorthand); DNS answer validation; redirect revalidation; response size/time/content-type limits; no local files, `file://`, JavaScript, archives or binaries.
- **Residual risk / not verified live:** no live outbound network tests were run; DNS validation and connection are separate steps, so full DNS-rebinding pinning remains a follow-up. Redirects are revalidated.

## 15. Exact files changed and added — COMPLETE

**Added — backend**

- `backend/app/services/product_identity.py`
- `backend/app/services/confidentiality.py`
- `backend/app/services/web_search/__init__.py`
- `backend/app/services/web_search/types.py`
- `backend/app/services/web_search/base.py`
- `backend/app/services/web_search/tavily.py`
- `backend/app/services/web_search/security.py`
- `backend/app/services/web_search/usage.py`
- `backend/app/services/web_search/service.py`
- `backend/tests/test_phase11_3_web.py`
- `backend/tests/test_phase11_3_identity_confidentiality.py`

**Modified — backend**

- `backend/.env.example`
- `backend/app/api/routes/chat.py`
- `backend/app/api/routes/meta.py`
- `backend/app/core/config.py`
- `backend/app/core/rate_limit.py`
- `backend/app/runtime/contracts.py`
- `backend/app/schemas/chat.py`
- `backend/app/services/chat.py`
- `backend/app/services/conversations.py`
- `backend/app/services/task_classification.py`
- `backend/tests/conftest.py`

**Added — frontend**

- `frontend/lib/confidentiality.ts`
- `frontend/lib/web-search.ts`
- `frontend/tests/phase11_3.test.tsx`

**Modified — frontend**

- `frontend/components/chat/ChatMessage.tsx`
- `frontend/components/chat/ChatWorkspace.tsx`
- `frontend/components/chat/Composer.tsx`
- `frontend/hooks/useChat.ts`
- `frontend/hooks/useSettings.tsx`
- `frontend/lib/api.ts`
- `frontend/lib/brand.ts`
- `frontend/lib/local-inference/model-config.ts`
- `frontend/lib/types.ts`

**Added — docs**

- `docs/WEB_INTELLIGENCE.md`
- `docs/PRODUCT_IDENTITY.md`
- `docs/CONFIDENTIALITY_AND_DISCLOSURE.md`
- `EMBERLINE_PHASE_11_3_REPORT.md`

**Modified — docs**

- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/SECURITY.md`
- `docs/DEPLOYMENT.md`

## 16. Database changes — COMPLETE

- No new database migration or schema change in Phase 11.3. Real web sources reuse existing `Message.attachments` JSON. Usage and cache are process-local. Existing Phase 11.2 migration `004_phase11_workspace.sql` is preserved unchanged by Phase 11.3.

## 17. Backend and frontend tests — COMPLETE

- Backend: `python -m pytest --disable-warnings` → **600 passed, 18 skipped** (baseline 487 passed/18 skipped; 18 skips are existing Phase 11/PostgreSQL/embedding skips requiring a test database; new Phase 11.3 tests use mocked providers only).
- Frontend: `npx vitest run` → **16 files, 190 passed** (15 new Phase 11.3 tests); `npm run lint` passed; `npm run typecheck` passed; `npm run build` passed.
- No live provider or paid search call was made in automated tests.

## 18. Remaining limitations — COMPLETE

- No live Tavily key or real request in this environment (see section 19).
- Usage/credit counters and cache are process-local, reset on restart and not shared across workers.
- DNS validation and connection are separate steps; DNS-rebinding pinning is a follow-up. JavaScript-heavy pages may yield limited extracted text.
- Public GitHub repository exposes source code; chat confidentiality cannot make it secret.
- Deterministic confidentiality patterns are defense in depth, not a formal DLP/red-team certification.
- Existing Phase 11.2 blockers remain: live authenticated browser QA needs a dedicated Supabase test project; local PostgreSQL/Docker unavailable, so `postgres-phase11` CI tests were not run locally.
- Frontend UI changes were tested with React Testing Library and build/typecheck/lint, not visually reviewed in a real browser in this phase.

## 19. Actual live search verification status — BLOCKED

- **Live internet search is not verified.** No `TAVILY_API_KEY` was configured, `WEB_SEARCH_ENABLED` remained false, and no real Tavily search/extraction request was sent.
- Verification requires an operator to set the Render backend variables, restart, confirm `meta/public` status, and run one manual query as described in `docs/DEPLOYMENT.md` section 14.

## 20. Production readiness — PARTIALLY COMPLETE

- **Ready for controlled deployment:** code, mocked tests, lint, typecheck and production build pass; key handling is server-only; search is off by default; no paid fallback; product identity and confidentiality are enforced and documented; Phase 11.2 work is preserved.
- **Not ready to claim fully production-verified:** live Tavily verification is blocked without a key; process-local usage limits need durable shared counters for multi-instance billing safety; source confidentiality requires a private repository; authenticated browser QA and PostgreSQL CI remain outstanding from Phase 11.2. Do not claim live search or complete security until those checks are done.
