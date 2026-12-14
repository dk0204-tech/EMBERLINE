# EMBERLINE PHASE 8.2 — POSTGRESQL, EMBEDDING AND RAG INTEGRATION VERIFICATION

## 1. PRESERVE EXISTING WORK

- Branch state inspected at start: HEAD `834c515 Add model orchestration and recommendations`.
  All Phase 3–8.1 uncommitted work preserved untouched except for the corrections
  listed below. Nothing was reset, committed, pushed or deployed.
- Existing lexical retrieval (`search_chunks`, Postgres `ts_rank`/`plainto_tsquery` +
  SQLite `keyword` fallback), chunking, OCR/ingest routes and chat integration are
  unchanged. Semantic/hybrid modes are additive opt-ins layered on lexical retrieval.
- Corrections made in this phase (each is a demonstrated defect, verified by inspection):
  1. Wrong example model revision replaced with the live-verified SHA (Section 2).
  2. Migration 001 comment/code contradiction removed: one explicit JSONB storage mode
     (Section 3).
  3. `pgvector_enabled` no longer described as switching storage/queries; it has no
     runtime effect today (Sections 3, 9).
  4. RLS enablement + owner-scoped policies added to migrations 001 and 002 (Section 6).
  5. `test_postgres_vector.py` corrected to actually execute the migration SQL files
     instead of `Base.metadata.create_all` (Section 4).
  6. `semantic_search` now also filters by configured revision, and `index_document`
     re-embeds when the stored revision differs (Sections 5, 7).

## 2. EMBEDDING MODEL VERIFICATION (live, metadata only — no inference calls)

Source: official Hugging Face Hub API
`GET https://huggingface.co/api/models/sentence-transformers/all-MiniLM-L6-v2?expand[]=...`
(metadata reads only; no paid inference, no model download).

| Field | Verified value |
|---|---|
| Repository ID | `sentence-transformers/all-MiniLM-L6-v2` |
| Exact immutable revision SHA | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` |
| Example revision in Phase 8.1 docs | `3862f88648a3b2e3f4f0d8c5d3b8a0e1f2d3c4b5` — **does not exist; removed everywhere** |
| Actual dimension | **384** |
| Licence | `apache-2.0` |
| Pipeline task | `sentence-similarity` (tag `feature-extraction` also present) |
| ONNX availability | Yes (`onnx/model.onnx` and quantized variants present in repo files) |
| Gated / disabled | Not gated, not disabled |

**Live Inference Providers mapping** (from the same Hub API response `inferenceProviderMapping`):
- `hf-inference` — status `live`, task `sentence-similarity`
- `deepinfra` — status `live`, task `feature-extraction`

Both expose a provider mapping. Note the task names differ by provider
(`sentence-similarity` vs `feature-extraction`); Emberline uses the OpenAI-compatible
Router endpoint `POST https://router.huggingface.co/v1/embeddings` with
`{"model": "<repo-id>", "input": [...]}` → `{"data":[{"index":0,"embedding":[...]}]}`.
A bare unauthenticated `POST /v1/embeddings` returns `401`, confirming the endpoint
exists and requires auth. A `GET /v1/models` listing returned no entry for this model
at audit time, so availability is taken from the Hub `inferenceProviderMapping`
(status `live`), not from the Router model list. Emberline does **not** claim a
successful authenticated embedding call — none was made (no paid inference).

Configuration: `Settings.embedding_revision` default is now the verified SHA above;
`embedding_dimensions` remains `None` by default (never assumed) — an operator using
this model should pin `EMBEDDING_DIMENSIONS=384` explicitly. When
`embedding_model_id` is empty the service fails closed with
`503 embedding_not_configured`; it never silently selects the first HOSTED READY model.

## 3. DATABASE SCHEMA CONSISTENCY — FINAL ANSWER

The Phase 8.1 report described both JSONB storage **and** an `extensions.vector(dim)`
column with SQL `<->` similarity. Inspection showed only one of these ever existed:
migration 001 created `embedding JSONB`, the ORM declared `JSON`, and no SQL `<->`
query path was implemented anywhere. The `vector(dim)` text was comments only.

**Chosen deployment (Phase 8.2): JSONB-only, one storage mode.**
- Migration 001: `embedding JSONB NOT NULL`, `dimensions INTEGER`, `model_id`,
  `revision`, `UNIQUE (chunk_id, model_id)`. No `vector(dim)` column is created.
- ORM `DocumentEmbedding.embedding` stays `JSON` (JSONB on PostgreSQL via the
  migration; SQLAlchemy `JSON` maps to JSONB on Postgres). Migration and ORM agree.
- Runtime similarity is Python `cosine_similarity` over a bounded candidate set
  (`MAX_SEMANTIC_CANDIDATES = 400`).
- The `vector` extension is still installed additively
  (`CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA extensions`) so a future,
  separate migration could add a native column — but no runtime code uses it today.
- `pgvector_enabled` is retained only as an operator intent signal; it changes
  nothing at runtime. Enabling it must never be mistaken for a storage switch.
- Dimensions are enforced in application code: stored `dimensions` must equal the
  configured dimension (when pinned), retrieval filters by model **and** revision
  **and** rejects length mismatches. Cross-space comparison is impossible by
  construction (mismatched rows are skipped, never silently compared).
- Rollback drops only `document_embeddings`, its indexes and its RLS policy. It
  never drops the shared `vector` extension or the `extensions` schema.
- The migration references no application environment variable.

Why not implement a real `vector(384)` column now: it hard-codes a dimension into
the schema (brittle for other models), requires the `pgvector` Python package and a
separate runtime query path, and cannot be integration-tested on this host
(Section 4). Safely supporting both modes through one migration is not possible
without a dimension-parameterized type, which PostgreSQL does not allow. One
truthful mode (JSONB) is therefore the correct deployment.

## 4. POSTGRESQL INTEGRATION TESTS — EXACT BLOCKER

`backend/tests/test_postgres_vector.py` (2 tests) requires a disposable local
PostgreSQL with the `vector` extension. **Result on this host: 2 skipped.**

Exact blocker: no usable `pg_ctl` binary exists. `initdb`/`postgres`/`psql` are not
on PATH, there is no `C:/Program Files/PostgreSQL`, `docker` is absent, and the
venv's `embedded_postgres` package is incomplete — its `pginstall/bin/` contains
`initdb.exe`/`postgres.exe`/`psql.exe` and `vector--*.sql` extension files but **no
`pg_ctl.exe`**, and `import embedded_postgres` itself fails
(`cannot import name 'pg_ctl'`). Skip reason emitted:
`Isolated PostgreSQL binaries not available (initdb/pg_ctl missing).`

Therefore the following were **NOT** verified against a real database and are not
claimed as passing: extension installation inside this test, migration execution on
PostgreSQL, vector distance ordering, dimension-mismatch rejection by the database,
hybrid retrieval on PostgreSQL, and RLS policy enforcement. The test file was
corrected so that, where PostgreSQL+pgvector exist (CI), the second test now
executes the real `001`/`002` migration SQL (after creating the pre-existing
`profiles`/`documents`/`document_chunks` tables via ORM, then dropping the
ORM-created embedding/collection tables so the SQL creates them). The first test
still exercises a scratch `vector(3)` table for `<->` ordering and dimension
rejection. No production Supabase instance was contacted.

## 5. JSONB FALLBACK TESTS (`backend/tests/test_phase8_2.py`)

All JSONB-path tests run on SQLite (SQLAlchemy `JSON` type) with a deterministic
fake embedder — no network, no paid calls:

| Case | Result |
|---|---|
| Valid embedding insert (2 chunks, dims recorded) | pass |
| Cosine similarity (identical/orthogonal/opposite) | pass |
| Zero vectors (either side) → `0.0`, no crash | pass |
| Non-finite stored value (`inf`) skipped at retrieval | pass |
| Dimension mismatch: `cosine_similarity` raises; stored row with wrong `dimensions` skipped | pass |
| Empty document → clean `AppError` on index, no corruption | pass |
| Model revision mismatch → no semantic hits; re-index under new revision replaces row | pass |
| Mixed model row (`model_id` changed) → ignored by active-model retrieval | pass |
| `_validate_vector` rejects `inf`/`nan`/bool/str/empty/non-list | pass |
| Lexical retrieval works with no embedding config | pass (`keyword` on SQLite) |
| Hybrid falls back to lexical when service unconfigured | pass |
| Hybrid falls back to lexical when upstream raises `embedding_unavailable` | pass |

## 6. OWNERSHIP AND RLS

- **Application filtering (primary enforcement).** The backend connects via
  `database_url` with a privileged (service-role-equivalent) Postgres role, which
  **bypasses RLS**. Safety therefore rests on application code, and every query in
  `semantic_index.py`/`document_index.py` filters by the authenticated `user_id`
  taken from the verified Supabase session (`user_required`). Verified by tests:
  semantic search for user B returns nothing over user A's documents; collection
  add rejects foreign documents; collection search by a non-owner raises
  `collection_not_found`; indexing another user's document raises
  `document_not_found`.
- **Service role does not bypass application checks.** Because the connection is
  privileged, RLS would not stop a bad query — the `user_id` predicates are what
  protect tenants, and they are present on every new query (embeddings, chunks,
  collections, membership joins through `Document.user_id`).
- **Database RLS (supplementary, now present).** Migrations 001/002 now
  `ENABLE ROW LEVEL SECURITY` and create owner-scoped policies
  (`user_id = (SELECT auth.uid())::uuid`; membership rows scoped via their parent
  collection). These protect any future user-scoped (anon/authenticated) direct DB
  access. They are **not** claimed as proof of service-role safety.
- **Separate testing:** user-scoped DB access (RLS) was **not** tested — it
  requires a live PostgreSQL+pgvector host (Section 4 blocker) and a Supabase-style
  `auth.uid()` role setup. Application ownership was tested separately and passed.
  The two are deliberately not conflated.

## 7. RETRIEVAL QUALITY TESTS (deterministic synthetic dataset)

Corpus: 3 documents / 4 chunks (animals, finance, food) with handcrafted 3-dim
fake vectors; queries chosen so lexical and semantic rankings differ. Measured
outcomes asserted in `test_phase8_2.py` — no general quality claim is made:

- **Lexical:** `stock bonds` ranks the finance chunk first; filename + page preserved.
- **Semantic:** `feline pet` (weak lexical overlap) ranks the cats chunk first
  (page 1, `animals.pdf`), score strictly decreasing.
- **RRF hybrid:** fused list is deduplicated (`(document_id, chunk_index, page)`
  unique) and ranks the both-lists winner first.
- **Page attribution / source preservation:** every hit carries `filename` + `page`.
- **Context truncation:** `build_document_context(max_chars=70)` admits only the
  top block; with a larger budget all blocks appear with the method label. Empty
  hits yield an empty context (never fabricated text).
- **Lexical fallback:** missing config and upstream outage both return lexical hits.
- **Cross-user:** user B semantic search returns `[]`.

These measurements describe this synthetic set only. No claim that semantic/hybrid
search beats lexical search in general — that would require a benchmarked corpus.

## 8. RERANKING STATUS

Implemented but **not configured**: `RerankingService.configured` is always
`False`; `POST /api/v1/rerank` returns passages in their incoming order with
`reranked: false` and invents no scores. This is the honest status — there is no
reranking model wired, and none is implied.

## 9. FULL REGRESSION — EXACT RESULTS

| Suite | Result |
|---|---|
| Backend (`pytest tests/`) | **327 passed, 3 skipped, 0 failed** (28.7s) |
| Phase 8.1 tests (`test_phase8_1.py`) | 20 passed |
| Phase 8.2 tests (`test_phase8_2.py`, new) | 8 passed |
| Phase 8 combined (`test_phase8_1.py` + `test_phase8_2.py`) | 28 passed |
| Postgres integration (`test_postgres_vector.py`) | **2 skipped** (blocker in Section 4) — these are the only skips besides 1 pre-existing OCR-related skip |
| Frontend (`npm run test`) | **110 passed (8 files), 0 failed** |
| Lint (`npm run lint`) | pass (exit 0) |
| Typecheck (`npm run typecheck`) | pass (exit 0) |
| Production build (`npm run build`) | pass (exit 0, all routes static) |

Mocked vs real: all embedding tests use fake embedders / `httpx.MockTransport` —
no network and no paid inference. All DB tests except the 2 skipped Postgres tests
run on in-memory SQLite; they validate application logic (ownership filtering,
JSON cosine, RRF), **not** PostgreSQL/pgvector/RLS behaviour. Pre-existing warning
only: `fitz` FutureWarning in `tests/test_ocr.py::test_pdf_text_extraction`.

## 10. PRODUCTION MIGRATION INSTRUCTIONS

Not executed in this phase. For an operator deploying later, per Supabase project:

1. Apply `backend/migrations/001_create_pgvector_and_embeddings.sql` (Up section):
   creates `extensions` schema + `vector` extension (additive, `IF NOT EXISTS`),
   the `document_embeddings` JSONB table, indexes, and RLS policy. Then apply
   `002_create_collections.sql` similarly. Both are additive; no existing
   document data is touched.
2. Set server-side env vars:
   ```
   EMBEDDING_MODEL_ID="sentence-transformers/all-MiniLM-L6-v2"
   EMBEDDING_REVISION="1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
   EMBEDDING_DIMENSIONS=384
   ```
   Leave `pgvector_enabled` unset/False — it has no runtime effect.
3. Existing documents simply have no embeddings until indexed via
   `POST /api/v1/documents/{id}/embed`.
4. Rollback: run each file's Down section. This drops only the Phase 8 tables,
   indexes and policies; it intentionally leaves the shared `vector` extension
   and `extensions` schema in place.

## 11. REMAINING LIMITATIONS

1. PostgreSQL+pgvector integration (extension install, migration execution on PG,
   native vector ordering, PG dimension rejection, RLS enforcement, PG hybrid
   ranking) is **unverified** — blocked by the missing `pg_ctl` on this host
   (Section 4). Re-run `tests/test_postgres_vector.py` where PostgreSQL+pgvector
   exist.
2. No authenticated embedding inference call was made; Router `/v1/embeddings`
   compatibility rests on the documented OpenAI-compatible shape + Hub live
   provider mapping, not on a captured successful response.
3. JSONB cosine is O(candidates) in Python, bounded at 400 candidates per query;
   there is no ANN index. A native pgvector migration remains future work and
   must be a separate, reviewed change (dimension-parameterized schema, ORM type,
   backfill).
4. Reranking is unavailable (`reranked: false` always).
5. Retrieval-quality evidence is a small synthetic set; no benchmarked claim that
   semantic/hybrid beats lexical.
6. `embedding_dimensions` is `None` by default; operators must pin it (384 for
   the verified model) for dimension enforcement to be strict from the first call.
