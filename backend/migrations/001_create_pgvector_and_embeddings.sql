-- +goose Up
-- Run this once per Supabase project. It is additive: never drops or renames
-- existing objects, and it does not destroy any document data.
-- Requires: project has a Supabase PostgreSQL database accessible via the
-- service-role connection string.
--
-- CHOSEN DEPLOYMENT SCHEMA (Phase 8.2): the ``embedding`` column is JSONB and
-- similarity is computed in Python with cosine over a bounded candidate set.
-- This migration deliberately has ONE storage mode. It does not create a
-- ``extensions.vector(dim)`` column and does not depend on any application
-- environment variable PostgreSQL cannot access.
--
-- The shared pgvector extension is still installed (additively, IF NOT EXISTS)
-- so a future, separate migration could add a native ``vector(dim)`` column
-- without schema/type ambiguity. A future pgvector migration must be
-- deliberate: it needs its own reviewed SQL, ORM type change, backfill and
-- runtime switch. It must never be inferred from ``pgvector_enabled`` alone.
--
-- Rollback below drops only this table/indexes. It preserves any shared
-- ``extensions`` schema and ``vector`` extension because other projects/
-- features may use them. This migration never removes existing shared
-- extensions.

-- 1. The embeddings table is created below. The ``extensions`` schema and
-- ``vector`` extension are reserved for a future, separate pgvector migration.
-- They are not required for the JSONB‑only storage mode.


-- 2. Embeddings table: one row per chunk per configured embedding model.
-- ``dimensions`` records the ACTUAL returned vector length. Application code
-- rejects rows whose dimension differs from the active configured dimension
-- and never compares vectors from different model/revision spaces.

CREATE TABLE IF NOT EXISTS document_embeddings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    chunk_id UUID NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    model_id TEXT NOT NULL,
    revision TEXT,
    dimensions INTEGER NOT NULL DEFAULT 0,
    embedding JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (chunk_id, model_id)
);

CREATE INDEX IF NOT EXISTS ix_document_embeddings_user_doc_model
    ON document_embeddings (user_id, document_id, model_id);

CREATE INDEX IF NOT EXISTS ix_document_embeddings_chunk_model
    ON document_embeddings (chunk_id, model_id);

-- 3. Row Level Security. The backend connects with the privileged service
-- role, which bypasses RLS; the application still filters every query by
-- ``user_id`` (see semantic_index). This policy protects any future
-- user-scoped (anon/authenticated) direct database access. It is NOT proof
-- that service-role application queries are safe — that proof is the
-- application-level filtering tested in test_phase8_2.py.
ALTER TABLE document_embeddings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS document_embeddings_owner_all ON document_embeddings;
CREATE POLICY document_embeddings_owner_all ON document_embeddings
    FOR ALL
    USING (user_id = (SELECT auth.uid())::uuid)
    WITH CHECK (user_id = (SELECT auth.uid())::uuid);


-- +goose Down
-- Additive rollback: drop only our new objects, leave any pgvector extension
-- that may be shared with other tables untouched.

DROP INDEX IF EXISTS ix_document_embeddings_chunk_model;
DROP INDEX IF EXISTS ix_document_embeddings_user_doc_model;

DROP TABLE IF EXISTS document_embeddings;

-- Do NOT drop the ``extensions`` schema or the ``vector`` extension here.
-- If other tables share it, dropping it would break unrelated data.
