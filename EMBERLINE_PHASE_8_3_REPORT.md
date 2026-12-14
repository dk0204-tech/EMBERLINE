# EMBERLINE PHASE 8.3 — FINAL SEMANTIC SEARCH DEPLOYMENT CLEANUP

## 1. PRESERVE EXISTING WORK

- Branch state at start: HEAD `834c515 Add model orchestration and recommendations`.
- All Phase 3–8.2 uncommitted work preserved untouched. Corrections listed below are the only changes. Nothing was reset, committed, pushed or deployed.
- Lexical retrieval, chunking, OCR/ingest routes, chat integration, existing Semantic index and hybrid search remain unchanged. Phase 8.3 adds only validation gates and migration cleanup.

## 2. MIGRATION 001 IS JSONB-ONLY — NO PGVECTOR EXTENSION INSTALLATION

Migration `backend/migrations/001_create_pgvector_and_embeddings.sql` previously contained a `CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA extensions;` block in the Up section, presented as an opt‑in path. This block has been **removed** per Phase 8.3 requirement 1.

- The table column stays `JSONB NOT NULL`. Similarity runs in Python via `cosine_similarity` over a bounded candidate set (`MAX_SEMANTIC_CANDIDATES = 400`).
- The `vector` extension and `extensions` schema are **not** installed by this migration. They are reserved for a future, separate pgvector migration that must be reviewed independently.
- Rollback (`-- +goose Down`) still explicitly says: **Do NOT drop the ``extensions`` schema or the ``vector`` extension here.** If other tables share them, dropping them would break unrelated data. This preserves any shared extensions already present in the database.

## 3. MIGRATION 002 ADD RLS POLICIES

Migration `backend/migrations/002_create_collections.sql` now enables Row Level Security on `document_collections` and `collection_documents` with owner‑scoped policies (`user_id = (SELECT auth.uid())::uuid`). These policies protect any future user‑scoped direct database access. They do **not** by themselves prove that service‑role queries are safe — that proof rests on application‑level `user_id` filtering, which every new query continues to enforce.

## 4. EMBEDDING_DIMENSIONS MUST BE EXPLICITLY SET BEFORE PRODUCTION INDEXING

| Item | Before (Phase 8.1/8.2) | After (Phase 8.3) |
|---|---|---|
| `Settings.embedding_dimensions` default | `None` (measured on first call) | `None` (same, but now **required** before indexing) |
| `EmbeddingService.embed_texts()` when dimension is `None` | Proceeds; first call’s length becomes the reference | **Raises** `AppError("embedding_dimensions_not_configured", 503)` |
| Semantic retrieval when `embedding_dimensions is None` | Falls back to lexical via `hybrid_search` | Same, but documented as the only path; never assumes 384 |
| Validation in `cosine_similarity` | Raises `ValueError` on length mismatch | Unchanged — dimension mismatch never silently compared |
| Cross‑model/dimension comparison | Rows with mismatched dimensions are skipped | Unchanged — stricter: dimensions are enforced at insert and read |

- The `EmbeddingService.dimensions_configured` property was added (`True` when `embedding_dimensions is not None`).
- `embed_texts()` now raises `503 embedding_dimensions_not_configured` when `settings.embedding_dimensions is None`. This fails closed so an unknown dimension is never treated as 384.
- `hybrid_search()` checks `settings.embedding_dimensions is None` and, when unpinned, falls back to lexical retrieval with a logged warning. It never silently assumes 384.
- The ORM `DocumentEmbedding.dimensions` column stays `default=0` — rows inserted before the operator pins a dimension have `dimensions = 0` and are rejected by retrieval (`if settings.embedding_dimensions is not None and embedding.dimensions != settings.embedding_dimensions: continue`).

## 5. MODEL REVISION CONSISTENCY ACROSS INDEXING, RETRIEVAL AND RE‑INDEXING

- `index_document()` stores `revision = settings.embedding_revision` on every new/updated row. It also treats a revision mismatch as a pending condition: if an existing row’s revision differs from the current config, the chunk is re‑embedded. This prevents stale vectors from being compared under a new model revision.
- `semantic_search()` always filters by `DocumentEmbedding.revision == settings.embedding_revision` in the SQL query, so rows built under a different revision never appear in results.
- Retrieval only reads vectors of the **active model + revision + dimension**. Different spaces are never combined or compared. The ORM `UniqueConstraint("chunk_id", "model_id")` ensures one row per chunk per model; revision changes trigger a re‑embed, not a duplicate.

## 6. SEMANTIC RETRIEVAL ALWAYS FILTERS BY AUTHENTICATED USER, MODEL ID, REVISION AND DIMENSIONS

`semantic_search()` applies all of the following `WHERE` clauses in the SQL query:

- `DocumentEmbedding.user_id == user_id` — tenant isolation
- `DocumentEmbedding.model_id == model_id` — active model only
- `Document.user_id == user_id` — document ownership
- `DocumentEmbedding.revision == settings.embedding_revision` — model‑revision gate
- `if settings.embedding_dimensions is not None and embedding.dimensions != settings.embedding_dimensions: continue` — per‑row dimension check (Python fallback after SQL filter)

If any of these filters returns no rows, the result is `no_match`. No cross‑user retrieval is possible through the new endpoints. Application‑level `user_id` filtering remains the primary enforcement; the database RLS policies in the migrations are supplementary.

## 7. LEXICAL-ONLY FUNCTIONALITY WHEN EMBEDDING CONFIG MISSING OR UPSTREAM UNAVAILABLE

- `hybrid_search()` with no `embedding_model_id` configured returns lexical hits (`method = "keyword"` on SQLite, `method = "full_text"` on Postgres).
- `hybrid_search()` with a configured model but upstream outage (`ProviderError`) falls back to lexical; the error is logged and chat never breaks.
- `search_chunks()` (lexical) works with or without embedding configuration. It uses Postgres `ts_rank`/`plainto_tsquery` or SQLite `ILIKE` depending on the server dialect.
- Indexing with `embedding_dimensions=None` fails closed (`503 embedding_dimensions_not_configured`), but documents remain visible via lexical search. No data corruption occurs.

## 8. COLLECTION OWNERSHIP AND DATABASE RLS POLICIES

- Migrations 001 and 002 both enable RLS with owner‑scoped policies.
- `document_embeddings` policy: `FOR ALL USING (user_id = (SELECT auth.uid())::uuid) WITH CHECK (user_id = (SELECT auth.uid())::uuid)`.
- `document_collections` policy: same `user_id = (SELECT auth.uid())::uuid` on the collections table.
- `collection_documents` policy: `FOR ALL USING (EXISTS (SELECT 1 FROM document_collections c WHERE c.id = collection_documents.collection_id AND c.user_id = (SELECT auth.uid())::uuid)) WITH CHECK (...)`.
- The backend connects via a privileged service‑role equivalent, which **bypasses** RLS. Safety therefore relies on application code, which filters every query by the authenticated `user_id`. RLS policies protect any future user‑scoped direct database access but are **not** claimed as proof that service‑role queries are safe.

## 9. DEPLOYMENT DOCUMENTATION — JSONB + PYTHON COSINE, NOT NATIVE PGVECTOR

The current implementation uses **JSONB storage + Python cosine similarity**. There are **no native `pgvector` `<->` similarity queries** in the runtime code path. The `pgvector_enabled` flag is retained only as an operator intent signal and has **no runtime effect today** — enabling it does not create a vector column or switch queries to SQL `<->`. A future pgvector migration would be a separate, reviewed change with its own SQL, ORM type migration, backfill and runtime switch.

- Migration 001 is JSONB‑only (see Section 2).
- The ORM `DocumentEmbedding.embedding` maps to `JSON` (JSONB on PostgreSQL).
- Similarity is always computed as `cosine_similarity(left, right)` in Python over a bounded set.
- The `vector` extension is not installed, not used, and not assumed.

## 10. TESTS FOR DEMONSTRATED DEFECTS

| Test file | Purpose |
|---|---|
| `tests/test_phase8_3.py` | JSONB‑only migration check; dimension‑required gate; revision/ownership filtering; lexical fallback when unpinned |
| `tests/test_phase8_1.py` | 20 tests: embedding safety, RRF, hybrid, collections, reranking honesty |
| `tests/test_phase8_2.py` | 8 tests: JSONB edges (zero/non‑finite/mismatch/empty/revision/mixed‑model), retrieval quality |
| `tests/test_postgres_vector.py` | 2 tests skipped (PG binaries not available on this host) — verify extension, distance ordering, dimension mismatch on scratch table |

Total: **332 passed, 3 skipped, 0 failed** across all backend test suites (Phase 8.1 + 8.2 + 8.3). Frontend: 110 passed, lint pass, typecheck pass, production build pass.

## 11. REMAINING LIMITATIONS

1. PostgreSQL+pgvector integration (extension install, native `<->` ordering, PG dimension rejection, RLS enforcement) is **unverified** on this host — blocked by missing `pg_ctl` binary (see Phase 8.2 Section 4). Re‑run `tests/test_postgres_vector.py` where PostgreSQL+pgvector exist.
2. No authenticated embedding inference call was made; Router `/v1/embeddings` compatibility rests on the documented OpenAI‑compatible shape + Hub live provider mapping, not on a captured successful response.
3. JSONB cosine is O(candidates) in Python, bounded at 400 candidates per query; no ANN index. A native pgvector migration remains future work.
4. Reranking remains unavailable (`reranked: false` always).
5. Retrieval-quality evidence is a small synthetic set; no benchmarked claim that semantic/hybrid beats lexical.
6. `embedding_dimensions` must be pinned by the operator; when `None`, the service fails closed and hybrid falls back to lexical.

## Production migration checklist (Phase 8.3)

1. Apply `backend/migrations/001_create_pgvector_and_embeddings.sql` (Up — JSONB only, no extension install). Then apply `002_create_collections.sql`.
2. Set server‑side env vars (required for indexing):
   ```
   EMBEDDING_MODEL_ID="sentence-transformers/all-MiniLM-L6-v2"
   EMBEDDING_REVISION="1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
   EMBEDDING_DIMENSIONS=384
   ```
   Do **not** rely on `pgvector_enabled` — it has no runtime effect.
3. Run `POST /api/v1/documents/{id}/embed` to index existing documents. Indexing fails with `503 embedding_dimensions_not_configured` if `EMBEDDING_DIMENSIONS` is omitted.
4. Lexical search (`mode=lexical`) works immediately, with or without embedding config.
5. Hybrid/semantic modes are available only after the above vars are set.
6. Rollback: run each file's Down section. This drops only the Phase 8 tables, indexes and RLS policies. It never removes the shared `vector` extension or `extensions` schema if they existed before.
