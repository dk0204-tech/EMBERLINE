# Emberline — Phase 12 Implementation Report

**Date:** 2026-12-19<br>
**Baseline:** `82a1c749382187e014ce631549a5cfbbd1124200` (Phase 11 candidate, now merged into main)<br>
**Current branch HEAD:** `5d3f11eff670ae86a1d499f04d38dbcc9584f5ae` (branch `phase-12-development`)<br>
**Working tree:** committed and pushed; PR #2 open against main. Not merged or deployed.<br>
**Roadmap:** `docs/PHASE12_ROADMAP.md` · **Tests:** `docs/PHASE12_TEST_REPORT.md`

## 1. Overall architecture

```text
Next.js Phase 11/12 workspace
  ProjectDetailView · LibraryWorkspace · ChatWorkspace · ChatMessage
        │ phase11Api / api (Bearer user JWT)
        ▼
FastAPI routes
  /api/v1/projects/{id}/collections · /knowledge
  /api/v1/collections · /{id}/documents · /{id}/search
  /api/v1/documents (ingest, search, /{id}/pages, /{id}/reindex)
  /api/v1/chat (context_scope + collection_id)
        ▼
Services
  knowledge.py (project↔collection links, union docs, overview)
  retrieval.py (scoped lexical/semantic/hybrid + metadata + dedupe + fallback)
  semantic_index.py (existing embeddings + RRF hybrid)
  project_context.py (chat scope resolution: auto/project/collection/global)
  document_index.py (chunking, lexical full-text/keyword, numbered prompt context)
  retrieval_evaluation.py (synthetic corpus + metrics + checks)
        ▼
PostgreSQL + RLS
  project_collections (migration 006) · documents indexing columns
  document_collections · collection_documents · project_documents
  documents · document_chunks · document_embeddings
```

Ownership is always derived from the verified Supabase token; project, collection,
document and conversation IDs from requests are verified against the caller. The backend
uses a privileged connection, so service filters are the primary isolation layer; RLS in
migration 006 is the second layer for user-scoped direct database access.

## 2. Features implemented

- **Knowledge collections:** preserved 12.1 create/rename/delete/add/remove/scoped search;
  added indexing status badges, retry/reindex action, retrieval mode selector, fallback
  metadata, and document/page deep links in Knowledge Library.
- **Project–collection intelligence:** attach multiple collections (duplicate-safe),
  detach without deleting data, list attached collections with document counts, project
  knowledge overview (collections, documents, indexed, awaiting, failed, retrieval
  availability), and collection options in Project Detail.
- **Project-aware chat:** explicit scope selector (`Project knowledge`, `Global chat`,
  collection options), attached-collection indicator, backend-enforced scope and owner
  checks, stale document selection cleared on scope change, persisted `document_source`
  attachments restored on conversation reload.
- **Retrieval abstraction:** lexical PostgreSQL full-text (or keyword on SQLite tests),
  semantic when a configured embedding provider exists, hybrid RRF when both are
  available, truthfully reported fallback (`fallback_reason`), request controls
  (`top_k`, `min_score`, dedupe, scope), and safe observability metadata.
- **Source-grounded answers:** numbered `[S1]…` context block with prompt-injection guard,
  source metadata carried through SSE and stored in message attachments, citations panel
  with filename, page, chunk, method, score, snippet, collection and link to the document
  page, plus a warning for unknown `[S#]` markers.
- **Ingestion lifecycle:** document indexing status/error/timestamp persisted and exposed;
  status badges explain why a document is unavailable; reindex retries embeddings only
  and fails closed when no embedding model is configured.
- **Retrieval evaluation:** deterministic synthetic corpus and CLI metrics/regression
  checks for ranking, owner/collection/project isolation, duplicate suppression and
  grounded citations without external paid calls.
- **Security:** RLS and unique constraints in migration 006, owner verification on
  attachments/pages/reindex/conversations, prompt injection wrapper, citation marker
  validation, no secret exposed to browser bundles.

## 3. Files added and modified

**Added backend**

- `backend/migrations/006_phase12_knowledge_intelligence.sql`
- `backend/app/services/knowledge.py`
- `backend/app/services/retrieval.py`
- `backend/app/services/retrieval_evaluation.py`
- `backend/tests/test_phase12_project_knowledge.py`
- `backend/tests/test_phase12_retrieval.py`
- `backend/tests/test_phase12_evaluation.py`
- `backend/tests/test_phase12_identity_regression.py`

**Modified backend**

- `app/database/models.py`, `schemas/chat.py`, `schemas/documents.py`, `schemas/phase11.py`
- `app/api/routes/chat.py`, `documents.py`, `projects.py`, `conversations.py`
- `app/services/project_context.py`, `workspace.py`, `document_index.py`
- `tests/test_conversations.py` (added persisted-detail regression and test storage stub)
- `tests/conftest.py` (added `app.services.account` to `GET_SETTINGS_MODULES` for PG test isolation)

**Modified frontend**

- `lib/types.ts`, `lib/phase11.ts`, `lib/phase11-api.ts`, `lib/api.ts`, `hooks/useChat.ts`
- `components/library/LibraryWorkspace.tsx`
- `components/projects/ProjectDetailView.tsx`
- `components/chat/ChatWorkspace.tsx`, `components/chat/ChatMessage.tsx`
- `app/phase11.css`

**Added frontend tests**

- `frontend/tests/phase12-project-knowledge.test.tsx`
- `frontend/tests/phase12-chat-context.test.tsx`
- `frontend/tests/phase12-knowledge-api.test.ts`

**Docs/screenshots**

- `docs/PHASE12_ROADMAP.md`, `docs/PHASE12_IMPLEMENTATION_REPORT.md`,
  `docs/PHASE12_TEST_REPORT.md`, `docs/ARCHITECTURE.md`, `README.md`,
  `docs/screenshots/README.md`
- 12 new screenshots in `docs/screenshots/phase12/` (plus existing 12.1 collection captures).

## 4. Database migrations

`006_phase12_knowledge_intelligence.sql` was created and applied **only** to the QA
Supabase project (`rencjjddyidjotnrwole`, verified from the database username and
`supabase_url` before applying). Applied statements: 11. Verified after apply:
`project_collections` exists, `documents` has `indexed_at`, `indexing_error`,
`indexing_status`, RLS is enabled and one policy exists. No Phase 11 migration was rerun;
production was not modified.

## 5. API endpoints

Added/changed (all authenticated via `user_required` unless noted):

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/projects/{id}/knowledge` | Project knowledge overview and retrieval availability |
| POST | `/api/v1/projects/{id}/collections` | Attach owned collections (`{collection_ids}`) |
| DELETE | `/api/v1/projects/{id}/collections/{collection_id}` | Detach collection without deleting it |
| POST | `/api/v1/documents` search `/api/v1/documents/search` | Unified retrieval with `mode`, `top_k`, `min_score`, `retrieval_metadata` |
| POST | `/api/v1/collections/{id}/search` | Scoped retrieval with mode and metadata |
| GET | `/api/v1/documents/{id}/pages` | Owner-only page/chunk source viewer |
| POST | `/api/v1/documents/{id}/reindex` | Idempotent embedding retry (503 without embedding model) |
| POST | `/api/v1/chat` | Accepts `context_scope` and `collection_id`; emits enriched `sources` and `meta` events |
| GET | `/api/v1/conversations/{id}` | Returns persisted messages and source attachments |

Project detail (`GET /api/v1/projects/{id}`) now includes `collections`. Existing
collection CRUD routes remain unchanged.

## 6. Frontend components

- **ProjectDetailView:** Project knowledge card with collection count, document/indexed
  counts, retrieval status, attached collection rows (Open `/library?collection=id`,
  Remove), multi-select attach form, success/error states.
- **ChatWorkspace:** scope `<select>` (project/global/collection), attached collection
  indicator, local-model limitation hint, resets document selection on scope change, maps
  persisted `document_source` attachments into sources.
- **ChatMessage:** numbered source panel (`S1`…), document/page links
  (`/library?doc=…&page=…`), chunk/method/score/collection metadata, retrieval metadata
  summary, unknown citation marker warning, grounding distinction note.
- **LibraryWorkspace:** indexing status badges and retry, retrieval mode selector,
  collection search metadata/fallback label, clickable filenames, source viewer with pages
  and highlighted page, `?collection=` and `?doc=&page=` deep links.

## 7. Retrieval methods

- **Lexical:** `search_chunks()` on PostgreSQL `to_tsvector` / `plainto_tsquery` labelled
  `full_text`; SQLite/test fallback labelled `keyword`.
- **Semantic:** existing JSONB embedding cosine path, only when embedding service is
  configured and dimensions are pinned.
- **Hybrid:** lexical + semantic candidates fused with Reciprocal Rank Fusion (RRF),
  duplicates removed, labelled `hybrid`.
- **Fallback:** no embedding model → lexical with `retrieval_metadata.fallback_reason =
  "embedding_not_configured"`; no retrieval-capable docs → `unavailable` / `no_match`;
  semantic failure falls back to lexical and records the reason. Semantic is never claimed
  without embeddings.

## 8. Citation format

The prompt context numbers retrieved chunks as `[S1]`, `[S2]` with filename and page and
instructs the model to cite only shown markers. API/chat source objects contain
`document_id`, `filename`, `page`, `chunk_index`, `retrieval`, `score`, `snippet`,
`collection`, optionally `url`; persisted as `document_source` attachments. The UI
renders `S1 …` entries with links to the owner-only page viewer and flags unknown
`[S#]` markers. Uncited sentences are labelled as model explanation or general knowledge.

## 9. Ingestion lifecycle

`upload → validate/storage check → extract → page segmentation → chunk generation →
lexical indexing → optional embeddings → indexed document`. States stored in
`documents.indexing_status`: `uploaded`, `processing`, `indexed`, `partially_indexed`,
`failed`; `indexing_error` and `indexed_at` are persisted. Existing duplicate-hash
protection (returns cached document with `duplicate: true`), bounded extraction/chunking
and safe cleanup remain. `GET /documents` exposes status; overview counts indexed
(status indexed/partially indexed with chunks), awaiting and failed. `POST
/documents/{id}/reindex` retries missing/changed embeddings idempotently and fails closed
with 503 `embedding_not_configured` when no embedding model is configured.

## 10. Evaluation metrics

Deterministic synthetic corpus: 6 documents, 5 queries, lexical `keyword` path on an
in-memory SQLite database (same service path as tests), `k=3`.
Latest measured output: **Precision@3 = 0.90, Recall@3 = 1.00, MRR = 1.00, nDCG@3 = 1.00**;
checks: `collection_isolation`, `project_scope_includes_attached_collection`,
`owner_isolation`, `duplicate_suppression`, `citation_grounded` all **true**; per-query
latency 2–7 ms. Method and limitations are printed by the CLI: small synthetic corpus,
lexical-only without embeddings; scores measure regression behaviour, not production
retrieval quality. Command: `python -m app.services.retrieval_evaluation` (run from
`backend` with the virtualenv).

## 11. Security and RLS

- Authentication uses the existing Supabase dependency; no request-body user ID is trusted.
- Project ownership, collection ownership, document ownership and conversation ownership
  are verified on every new/changed route; foreign IDs return 404.
- `project_collections` has foreign keys, unique `(project_id, collection_id)`, indexes,
  RLS enabled and an owner policy also requiring matching project/collection owners.
- Document text enters prompts inside an explicit untrusted-data wrapper; instructions in
  documents cannot override scope or security rules.
- Citations use only retrieved sources; UI flags unknown markers; source viewer is
  owner-only.
- No access tokens or secret keys are logged or included in frontend bundles.
- QA debug scripts and sensitive QA files were removed from the current branch (commit
  `5d3f11e`). The identified disposable QA account was deleted from the dedicated QA
  project.
- Historical credential exposure in commit `5ee0b7e` remains documented; Git history has
  not been rewritten. Do not claim that historical exposure has been erased.

## 12. Test totals

- Backend full suite: **721 passed, 31 skipped** (`pytest -o addopts="" -q`, SQLite/host
  tests; PostgreSQL-only suites skipped because no disposable `TEST_DATABASE_URL`).
- PostgreSQL integration suites: **26 passed** on disposable local PG 16.16
  (`test_postgres_phase12.py` 2, `test_postgres_jsonb.py` 6, `test_postgres_audio.py` 6,
  `test_postgres_phase11.py` 4, `test_postgres_web_search_accounting.py` 10).
- Targeted Phase 12 + conversations: **37 passed** (32 Phase 12 tests plus 5 conversation tests).
- Frontend lint: **0 errors**, 8 pre-existing warnings.
- Frontend typecheck: **PASS**.
- Frontend tests: **21 files, 204 tests passed**.
- Frontend production build: **PASS**.
- Details and exact commands: `docs/PHASE12_TEST_REPORT.md`.

## 13. CI results

Remote CI verified on branch `phase-12-development`:
- Run `50469262583` (push): **success**, 9/9 jobs (HEAD `5d3f11eff670ae86a1d499f04d38dbcc9584f5ae`).
- Run `50470432400` (pull_request): **success**, 9/9 jobs.
- Jobs: backend, frontend, training, docker, postgres-jsonb, postgres-audio, postgres-phase11,
  postgres-web-search-accounting, postgres-phase12.
- Vercel preview is ready. Production deployment has not occurred.

## 14. Screenshots

Captured with a local production build against the local backend on the QA database, with
synthetic QA project/collection/document, at 1440×900, 768×1024 and 390×844:
`project-knowledge-*`, `library-search-*`, `source-viewer-*`,
`project-chat-citations-*` in `docs/screenshots/phase12/`; existing 12.1
`library-collections-*` retained. No tokens, passwords or private data are visible. The
displayed citation conversation was seeded in QA to verify persisted source rendering and
conversation detail; no live paid provider chat call was made.

## 15. Performance observations

- Evaluation synthetic queries took 2–7 ms (SQLite, 6 documents).
- Live QA collection lexical search (`full_text`, 2 documents) returned 1 hit with
  `retrieval_metadata` and reported `duration_ms: 2373` on the first cold pooler request;
  no benchmark or production claim is made from a single cold measurement.
- Project knowledge uses bounded queries (200-document cap) and batched counts; chat
  retrieval applies `top_k`/dedupe and bounded context construction. Not profiled under
  load.

## 16. Known limitations

- Semantic/hybrid live verification **NOT TESTED**: no embedding provider/model is
  configured in local QA; semantic/hybrid paths are covered with deterministic fake
  embedding services in tests, and live lexical fallback is verified.
- PostgreSQL integration suites (RLS, migrations 003–005) **TESTED** with disposable local PG 16.16 at
  127.0.0.1:55433; all 26 tests across 5 suites pass: `test_postgres_phase12.py` 2,
  `test_postgres_jsonb.py` 6, `test_postgres_audio.py` 6, `test_postgres_phase11.py` 4,
  `test_postgres_web_search_accounting.py` 10. Migration 006 audit verified FK ON DELETE CASCADE,
  unique `(project_id, collection_id)`, indexes `ix_project_collections_user_project`,
  `ix_project_collections_collection`, RLS enabled and `project_collections_owner_all` policy
  with `auth.uid()` USING and WITH CHECK. Two-user attach/detach/unauthorized and
  cross-owner denial verified.
- Existing SMTP `.test` email blocker from Phase 11 remains; unrelated to Phase 12.
- Semantic quality metrics and large-corpus performance are not measured; evaluation
  scores are synthetic regression metrics only.
- Live paid-provider chat was not invoked; the citation panel screenshot uses seeded QA
  conversation data persisted through the same `document_source` attachment contract.
- Phase 12 changes are committed and pushed; remote CI passed 9/9 jobs. Deployment pending authorization.

## 17. Rollback guidance

1. Revert the frontend and backend source/doc/test changes for Phase 12 locally (do not
   reset the branch or discard preserved Phase 11/12.1 work).
2. Database rollback for QA only: execute the `-- +goose Down` section of migration 006
   (drops `documents` indexing columns/constraint and `project_collections`). This leaves
   Phase 11 tables and documents intact. Back up any needed `project_collections` rows
   first.
3. Do not rerun Phase 11 migrations; do not run destructive image migration.
4. Delete QA synthetic project, collection, uploaded demo document and seeded conversation
   if cleanup is wanted; the existing QA test project/document were preserved. These
   synthetic QA fixtures currently remain in QA for screenshot reproducibility.

## 18. Git status and HEAD

- Branch: `phase-12-development`
- HEAD: `5d3f11eff670ae86a1d499f04d38dbcc9584f5ae`
- Baseline Phase 11 SHA: `82a1c749382187e014ce631549a5cfbbd1124200` (now merged into main as `12c0082c5b1769248836f88617a63aec21992c08`)
- Committed and pushed to `origin/phase-12-development`. PR #2 open against main.
- No merge or deploy was performed.

Modified/untracked working tree files:

```text
M  backend/app/api/routes/chat.py
M  backend/app/api/routes/conversations.py
M  backend/app/api/routes/documents.py
M  backend/app/api/routes/projects.py
M  backend/app/database/models.py
M  backend/app/schemas/chat.py
M  backend/app/schemas/documents.py
M  backend/app/schemas/phase11.py
M  backend/app/services/document_index.py
M  backend/app/services/project_context.py
M  backend/app/services/workspace.py
M  backend/tests/test_conversations.py
M  frontend/app/phase11.css
M  frontend/components/chat/ChatMessage.tsx
M  frontend/components/chat/ChatWorkspace.tsx
M  frontend/components/library/LibraryWorkspace.tsx
M  frontend/components/projects/ProjectDetailView.tsx
M  frontend/hooks/useChat.ts
M  frontend/lib/api.ts
M  frontend/lib/phase11-api.ts
M  frontend/lib/phase11.ts
M  frontend/lib/types.ts
?? backend/app/services/knowledge.py
?? backend/app/services/retrieval.py
?? backend/app/services/retrieval_evaluation.py
?? backend/migrations/006_phase12_knowledge_intelligence.sql
?? backend/tests/test_phase12_evaluation.py
?? backend/tests/test_phase12_identity_regression.py
?? backend/tests/test_phase12_project_knowledge.py
?? backend/tests/test_phase12_retrieval.py
?? backend/tests/test_postgres_phase12.py
?? frontend/tests/phase12-chat-context.test.tsx
?? frontend/tests/phase12-knowledge-api.test.ts
?? frontend/tests/phase12-project-knowledge.test.tsx
?? docs/screenshots/phase12/<12 new Phase 12 screenshots>
```

Pre-existing untracked QA/Playwright helper files at the repository root were left as found
and are not part of this change.

## 19. Recommended next product milestone

Phase 13: **Knowledge Operations and Collaboration Readiness** — add an embedding provider
configuration/health panel with real semantic/hybrid QA verification, a disposable
PostgreSQL CI database for migration 006/RLS integration tests, citation export and
conversation analytics, and knowledge freshness/versioning for re-ingested documents.
Requires explicit owner authorization before any commit, push, deploy or paid provider
use.
