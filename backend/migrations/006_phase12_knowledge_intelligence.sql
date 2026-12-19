-- +goose Up
-- Phase 12: project-collection intelligence and document indexing status.
-- Additive only. Existing rows and Phase 11 objects are preserved.
--
-- project_collections links a user's project to a user's collection. Both
-- sides must belong to the same owner. Deleting a project or a collection
-- removes only the link row; documents and collections are never deleted by
-- detaching a collection.

CREATE TABLE IF NOT EXISTS project_collections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    collection_id UUID NOT NULL REFERENCES document_collections(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, collection_id)
);

CREATE INDEX IF NOT EXISTS ix_project_collections_user_project
    ON project_collections (user_id, project_id);
CREATE INDEX IF NOT EXISTS ix_project_collections_collection
    ON project_collections (collection_id);

ALTER TABLE project_collections ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS project_collections_owner_all ON project_collections;
CREATE POLICY project_collections_owner_all ON project_collections
    FOR ALL
    USING (
        user_id = (SELECT auth.uid())::uuid
        AND EXISTS (
            SELECT 1 FROM projects p
            WHERE p.id = project_collections.project_id
              AND p.user_id = (SELECT auth.uid())::uuid
        )
        AND EXISTS (
            SELECT 1 FROM document_collections c
            WHERE c.id = project_collections.collection_id
              AND c.user_id = (SELECT auth.uid())::uuid
        )
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())::uuid
        AND EXISTS (
            SELECT 1 FROM projects p
            WHERE p.id = project_collections.project_id
              AND p.user_id = (SELECT auth.uid())::uuid
        )
        AND EXISTS (
            SELECT 1 FROM document_collections c
            WHERE c.id = project_collections.collection_id
              AND c.user_id = (SELECT auth.uid())::uuid
        )
    );

-- Document lifecycle status. Existing documents were indexed before this
-- migration, so the default keeps them searchable.
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS indexing_status TEXT NOT NULL DEFAULT 'indexed';
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS indexing_error VARCHAR(400);
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS indexed_at TIMESTAMPTZ;
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_indexing_status_check;
ALTER TABLE documents ADD CONSTRAINT documents_indexing_status_check
    CHECK (indexing_status IN ('uploaded', 'processing', 'indexed', 'partially_indexed', 'failed'));

-- +goose Down
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_indexing_status_check;
ALTER TABLE documents DROP COLUMN IF EXISTS indexed_at;
ALTER TABLE documents DROP COLUMN IF EXISTS indexing_error;
ALTER TABLE documents DROP COLUMN IF EXISTS indexing_status;
DROP TABLE IF EXISTS project_collections;
