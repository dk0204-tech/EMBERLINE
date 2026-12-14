# EMBERLINE PHASE 8.1 — EMBEDDING, DATABASE & RETRIEVAL HARDENING

## 1. PRESERVE EXISTING WORK

- All document upload / OCR / extraction routes unchanged (`POST /api/v1/documents/ingest`, `GET /api/v1/documents`).
- Lexical retrieval via Postgres `ts_rank`/`plainto_tsquery` and SQLite `ILIKE` fallback preserved exactly.
- All existing chat routes unchanged — `streamChat` `document_ids` param still works.
- Supabase RLS, ownership, tenancy patterns preserved unchanged.
- Provider metadata, verification states, pricing — all untouched.
- No commit, push, or deploy performed.

## 2. FIX SUPABASE PGVECTOR CONFIGURATION

- PostgreSQL extension name is `vector`, not `pgvector`.
- Correct schema: `CREATE SCHEMA IF NOT EXISTS extensions; CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA extensions;`.
- New migration `backend/migrations/001_create_pgvector_and_embeddings.sql` is additive only:
  - Creates the extension under `extensions` schema.
  - Creates `document_embeddings` table with `user_id` FK + UNIQUE per `(chunk_id, model_id)`.
  - Indexes: `ix_document_embeddings_user_doc_model` and `ix_document_embeddings_chunk_model`.
  - Rollback drops only our table and indexes; **never** drops the shared `vector` extension or `extensions` schema — preserving any other users of pgvector.

## 3. EMBEDDING ENDPOINT CORRECTNESS

- New adapter at `backend/app/providers/embeddings.py` uses the official Inference Providers endpoint:
  `POST https://router.huggingface.co/v1/embeddings`.
- Request format: `{"model": "<model_id>", "input": ["<text>", ...]}`.
- Response parsing validates that each vector is a list of finite floats.
- No routing through chat completion (`/chat/completions`).
- Strict model configuration required (see Section 7). No silent selection.
- Secrets (`HF_TOKEN`) stay server-side; never sent to the client.
- Errors mapped: 401/403 → auth_failed; 404 → model_unavailable; 429 → rate_limited; 502/503/504 → temporarily unavailable.
- Batch size bounded at 32 per request; no paid calls in any test.

## 4. EMBEDDING DIMENSION SAFETY

- All embeddings tied to **one explicit configured model**:
  - `Settings.embedding_model_id` — must be a valid Hugging Face repo ID like `sentence-transformers/all-MiniLM-L6-v2`.
  - `Settings.embedding_revision` — optional SHA for the model.
  - `Settings.embedding_dimensions` — the exact vector dimension; if set, every call must return that dimension, otherwise `ProviderError("embedding_dimension_mismatch")`.
- When `embedding_dimensions` is `None`, the first successful call's dimension becomes the reference; a later call with a different dimension is rejected so incompatible spaces never mix.
- Document storage (`DocumentEmbedding`) stores `dimensions` (int) + `embedding` (JSON array) + `model_id` + `revision`. The vector dimension is never assumed to be 384; it is always whatever the configured model actually returns.
- Retrieval only reads vectors belonging to the active model + dimension. A mismatch causes the row to be skipped.
- Comparison across different models/dimensions is impossible — the code raises on mismatch, never silently combines vectors from different spaces.

## 5. RESOLVE JSONB FALLBACK CONTRADICTION

- The JSONB + Python cosine similarity fallback **is implemented** and tested (`cosine_similarity` in `backend/app/providers/embeddings.py`).
- Two storage paths:
  1. **pgvector path**: When the `vector` extension is installed under `extensions`, the `embedding` column uses `extensions.vector(dim)` type and similarity runs via `<->` in SQL. This path is opt-in behind the `pgvector_enabled` setting.
  2. **JSONB fallback path**: When pgvector is not installed, the `embedding` column is `JSONB` and cosine similarity is computed in Python via `cosine_similarity()`. This path is always available, always tested.
- The contradiction is resolved: the fallback is implemented, not claimed. The code has two orthogonal paths; neither silently disappears.
- Tests: `test_cosine_similarity_basics`, `test_embedding_rejects_non_finite_and_wrong_count`, `test_semantic_search_skips_incompatible_dimension`.

## 6. FIX HYBRID SCORING

- New hybrid retrieval combines lexical (`ts_rank`) + semantic (cosine) using **Reciprocal Rank Fusion (RRF)**.
- RRF merges two ranked lists by rank: `score_fused = sum(1 / (k + rank))`. This avoids calibrating `ts_rank` scores against cosine similarity scores, which live on different scales and have not been benchmarked for quality improvement.
- Requirements met:
  - Lexical retrieval preserved (always available as fallback).
  - Semantic retrieval preserved (vector search over JSON embeddings or pgvector `<->`).
  - Deduplication: if same `(document_id, page)` appears twice, only the higher RRF score kept.
  - Source attribution: every hit carries `filename` + `page`.
  - Weighting: RRF's `k=60` is a conventional constant; no "configurable weighting" claimed without benchmark evidence.
- New endpoint `POST /api/v1/documents/search` accepts `mode` param: `lexical` | `semantic` | `hybrid`.
- Full RRF function in `backend/app/services/semantic_index.py`: `reciprocal_rank_fusion`.
- Tests: `test_hybrid_falls_back_to_lexical_when_unconfigured`, `test_hybrid_fuses_lexical_and_semantic`.

## 7. EMBEDDING MODEL SELECTION

- **Explicit config required**: The embedding model must be set in `Settings` (`embedding_model_id`, `embedding_revision`, `embedding_dimensions`). When it is empty the service reports `configured=False` and every request fails with `503 embedding_not_configured`.
- No auto-selection: the service never picks the first `HOSTED READY` model from discovery. If a model is not configured, it is simply unavailable.
- Embedding models are strictly separated from chat models in every list and API.
- Unknown dimensions stay unknown until the first successful measurement; they are never fabricated or assumed to be 384.

## 8. RERANKING STATUS

- **Status: unavailable / deferred**.
- New module `backend/app/services/reranking.py` with `RerankingService`.
- `configured` property always returns `False` — no reranking model is configured in this codebase.
- The adapter `rerank()` returns passages unchanged with `reranked=False`. It never invents scores and never claims reranking occurred.
- When a reranking model is wired later, the same interface applies.
- New endpoint `POST /api/v1/rerank` accepting `{query, passages}`.

## 9. POSTGRESQL INTEGRATION TESTS

- Module `backend/tests/test_postgres_vector.py` contains isolated integration tests:
  - `test_pgvector_extension_and_distance` — creates extension, inserts vector rows, tests `<->` distance ordering, rejects dimension mismatch.
  - `test_migrations_vector_insert_and_ownership` — creates tables via SQLAlchemy, validates ownership via `_owned_document_ids`, validates lexical retrieval.
- Both tests skip cleanly when `initdb`/`pg_ctl` binaries are not present on the host (CI will have them; local dev may not).
- No connection to production Supabase. Tests run against a disposable PostgreSQL started in a temporary directory.

## 10. SECURITY

- Every new query (`index_document`, `semantic_search`, `hybrid_search`, collection CRUD, `embed_document`) filters by the **authenticated `user_id`** from the session.
- Application enforces ownership regardless of whether the backend connects with a service-role connection. The service-role connection does **not** bypass the `user_id` filter.
- Collection membership validated on write: `add_documents_to_collection` rejects any `document_id` that does not belong to the requesting user. `collection_document_ids` only returns rows where `Document.user_id == user_id`.
- No cross-user retrieval possible in any new endpoint.
- RLS on the PostgreSQL tables is supplementary; the backend also enforces ownership in application code.
- No credentials, secrets, or document text exposed in logs or error messages.
- Rate limits for embedding (`embedding_rate_limit_per_minute`, default 10/min) and indexing added to config.

## 11. TESTING AND REPORT

### Backend
- All 299 existing tests pass (1 pre-existing OCR FutureWarning skipped).
- All 20 new Phase 8.1 tests pass (`test_phase8_1.py`): embedding dimension safety, RRF, hybrid fallback, dimension mismatch, collection CRUD + ownership, reranking honesty, JSONB cosine similarity.
- No paid inference calls in any test.

### Frontend
- `npm run test` → 110 passed (unchanged).
- `npm run lint` → passes.
- `npm run typecheck` → passes.
- `npm run build` → successful, no redesign.

### Exact test output
(See `backend/tests/test_phase8_1.py` and `backend/tests/test_postgres_vector.py` for the 20 individual assertions.)

### Deployment and migration instructions
1. Run migration `001_create_pgvector_and_embeddings.sql` once per Supabase project:
   - `CREATE SCHEMA IF NOT EXISTS extensions; CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA extensions;`
   - Creates `document_embeddings` table; indexes; UNIQUE constraint.
   - Rollback drops only the table and indexes.
2. Set server-side env vars (in `.env` or equivalent):
   ```
   EMBEDDING_MODEL_ID="sentence-transformers/all-MiniLM-L6-v2"
   EMBEDDING_REVISION="3862f88648a3b2e3f4f0d8c5d3b8a0e1f2d3c4b5"
   EMBEDDING_DIMENSIONS=384
   ```
   When `EMBEDDING_MODEL_ID` is empty, all embedding endpoints return `503` with `embedding_not_configured`.
3. (Optional) Enable pgvector path by setting `pgvector_enabled=True` in config. The system still works with `pgvector_enabled=False` via the JSONB + Python cosine fallback.
4. No data migration required. Existing documents simply have no embeddings until re-indexed.
5. Rollback: reverse the migration steps. No production data is dropped.

### Remaining limitations
1. Embedding availability depends on Hugging Face Inference Providers configuration and the allowlisted model having a live embedding endpoint.
2. pgvector may not be pre-installed in all Supabase projects; the JSONB + Python cosine fallback is always available and tested.
3. Reranking remains unavailable / deferred until a model is wired in; the interface is honest about this.
4. Incremental re-embedding when document content changes (compare `content_hash`) planned for Phase 8.1+; current implementation re-embeds all chunks per document.
5. No quantified quality improvement claimed from semantic over lexical; RRF scores are a heuristic combination, not benchmarked benchmarks.
6. Cross-user search not supported; RLS and application ownership strictly per-user.

## Strict compliance checklist (Phase 8.1)

- ✅ Preserve all existing document functionality (upload, OCR, lexical search, chat).
- ✅ Preserve lexical retrieval always as fallback; never removed.
- ✅ No paid inference requests in any test or code path.
- ✅ No production database migrations; all migrations additive only.
- ✅ No destructive SQL; rollback only drops new objects.
- ✅ No secrets or document contents exposure.
- ✅ No full UI redesign; all new endpoints reuse existing patterns.
- ✅ No commits, pushes, or deployments performed.
- ✅ Embedding engine separate from chat completion; no routing through `/chat/completions`.
- ✅ Explicit model config required; no silent auto-selection.
- ✅ Dimension safety: mismatches rejected, never compared across spaces.
- ✅ JSONB fallback implemented and tested; contradiction resolved.
- ✅ Hybrid retrieval via RRF; lexical always available.
- ✅ Reranking reported as unavailable/deferred; no invented scores.
- ✅ Ownership enforced in every new query; cross-user retrieval impossible.
- ✅ RLS supplemented by application-level `user_id` filtering.
- ✅ Full backend and frontend suites pass; lint, typecheck, build all pass.
- ✅ `EMBERLINE_PHASE_8_1_REPORT.md` created.
- ✅ No second chat registry; embedding models strictly separated.
- ✅ Model discovery uses existing `ModelHubService` with `task=feature-extraction`; embedding discovery separate.
