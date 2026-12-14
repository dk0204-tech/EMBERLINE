-- +goose Up
-- Collections store only document references. They never duplicate content
-- and never hold documents from another user (checked by the API on write).
--
-- RLS: enabled below. The backend uses a privileged service-role connection
-- and enforces ownership in application code; these policies protect any
-- future user-scoped direct database access. They do not by themselves prove
-- that service-role queries are safe.

CREATE TABLE IF NOT EXISTS document_collections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_document_collections_user
    ON document_collections (user_id, updated_at);

CREATE TABLE IF NOT EXISTS collection_documents (
    collection_id UUID NOT NULL REFERENCES document_collections(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (collection_id, document_id)
);

CREATE INDEX IF NOT EXISTS ix_collection_documents_doc
    ON collection_documents (document_id);

-- Row Level Security, scoped to the owning user. ``collection_documents``
-- has no user_id column, so membership rows are visible only through a
-- collection belonging to the caller.
ALTER TABLE document_collections ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS document_collections_owner_all ON document_collections;
CREATE POLICY document_collections_owner_all ON document_collections
    FOR ALL
    USING (user_id = (SELECT auth.uid())::uuid)
    WITH CHECK (user_id = (SELECT auth.uid())::uuid);

ALTER TABLE collection_documents ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS collection_documents_owner_all ON collection_documents;
CREATE POLICY collection_documents_owner_all ON collection_documents
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM document_collections c
            WHERE c.id = collection_documents.collection_id
              AND c.user_id = (SELECT auth.uid())::uuid
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM document_collections c
            WHERE c.id = collection_documents.collection_id
              AND c.user_id = (SELECT auth.uid())::uuid
        )
    );


-- +goose Down
DROP INDEX IF EXISTS ix_collection_documents_doc;
DROP TABLE IF EXISTS collection_documents;
DROP INDEX IF EXISTS ix_document_collections_user;
DROP TABLE IF EXISTS document_collections;
