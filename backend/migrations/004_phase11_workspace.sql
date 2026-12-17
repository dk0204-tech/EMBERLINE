-- +goose Up
-- Phase 11: personal workspace, projects, prompts, workflows, memory and Forge.
-- Additive only. Every user-owned table has owner-scoped RLS. The backend uses
-- a privileged connection and enforces ownership in application code as well.
-- Model weight binaries are never stored here; ForgeArtifact stores metadata.

ALTER TABLE profiles ADD COLUMN IF NOT EXISTS onboarding_completed BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE user_preferences ADD COLUMN IF NOT EXISTS default_response_mode TEXT NOT NULL DEFAULT 'balanced';
ALTER TABLE user_preferences ADD COLUMN IF NOT EXISTS default_model TEXT;
ALTER TABLE user_preferences ADD COLUMN IF NOT EXISTS memory_enabled BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS workspaces (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT 'Personal workspace',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_workspaces_user ON workspaces (user_id);

CREATE TABLE IF NOT EXISTS projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT 'folder',
    instructions TEXT NOT NULL DEFAULT '',
    preferred_model TEXT,
    archived BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_projects_user_updated ON projects (user_id, updated_at DESC);

ALTER TABLE conversations ADD COLUMN IF NOT EXISTS project_id UUID REFERENCES projects(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_conversations_project ON conversations (project_id);

CREATE TABLE IF NOT EXISTS project_documents (
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, document_id)
);
CREATE INDEX IF NOT EXISTS ix_project_documents_document ON project_documents (document_id);

CREATE TABLE IF NOT EXISTS memory_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    scope TEXT NOT NULL DEFAULT 'global' CHECK (scope IN ('global', 'project')),
    project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (scope = 'global' OR project_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ix_memory_entries_user_scope ON memory_entries (user_id, scope);

CREATE TABLE IF NOT EXISTS saved_prompts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    tags JSONB,
    favorite BOOLEAN NOT NULL DEFAULT FALSE,
    current_version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_saved_prompts_user_updated ON saved_prompts (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS prompt_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prompt_id UUID NOT NULL REFERENCES saved_prompts(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (prompt_id, version)
);

CREATE TABLE IF NOT EXISTS workflows (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_workflows_user_updated ON workflows (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS workflow_steps (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    instruction TEXT NOT NULL,
    model TEXT,
    input_from INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_workflow_steps_workflow_position ON workflow_steps (workflow_id, position);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'interrupted')),
    input TEXT NOT NULL DEFAULT '',
    output TEXT,
    error VARCHAR(400),
    cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
    lease_owner VARCHAR(120),
    lease_expires_at TIMESTAMPTZ,
    attempt INTEGER NOT NULL DEFAULT 0,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_workflow_runs_user_created ON workflow_runs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_workflow_runs_status_lease ON workflow_runs (status, lease_expires_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_workflow_runs_one_active ON workflow_runs (workflow_id) WHERE status IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS workflow_run_steps (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    instruction TEXT NOT NULL,
    model TEXT,
    resolved_model TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled')),
    input TEXT,
    output TEXT,
    error VARCHAR(400),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_workflow_run_steps_run_position ON workflow_run_steps (run_id, position);

CREATE TABLE IF NOT EXISTS forge_datasets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    license TEXT NOT NULL,
    license_url TEXT,
    task_category TEXT NOT NULL DEFAULT 'general',
    language TEXT NOT NULL DEFAULT 'en',
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'validated',
    content_hash VARCHAR(64) NOT NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    entries JSONB,
    quality_report JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_forge_datasets_user_updated ON forge_datasets (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS forge_experiments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    run_id VARCHAR(100) NOT NULL,
    name TEXT NOT NULL,
    base_model TEXT NOT NULL,
    base_revision VARCHAR(64) NOT NULL,
    dataset_id UUID REFERENCES forge_datasets(id) ON DELETE SET NULL,
    dataset_version INTEGER,
    dataset_hash VARCHAR(64),
    config JSONB,
    library_versions JSONB,
    hardware JSONB,
    status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'queued', 'running', 'completed', 'failed', 'cancelled')),
    loss_history JSONB,
    validation_metrics JSONB,
    checkpoint_paths JSONB,
    error TEXT,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_forge_experiments_user_created ON forge_experiments (user_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_forge_experiments_user_run ON forge_experiments (user_id, run_id);

CREATE TABLE IF NOT EXISTS forge_evaluations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    experiment_id UUID REFERENCES forge_experiments(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    base_model TEXT NOT NULL,
    candidate_model TEXT NOT NULL,
    dataset_version VARCHAR(64),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    results JSONB,
    category_results JSONB,
    regression_flags JSONB,
    promotion_eligible BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_forge_evaluations_user_created ON forge_evaluations (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS forge_artifacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    experiment_id UUID REFERENCES forge_experiments(id) ON DELETE SET NULL,
    evaluation_id UUID REFERENCES forge_evaluations(id) ON DELETE SET NULL,
    identity TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'adapter',
    version VARCHAR(40) NOT NULL DEFAULT '0.1.0',
    base_model TEXT NOT NULL,
    base_revision VARCHAR(64) NOT NULL,
    artifact_uri TEXT NOT NULL,
    checksum_sha256 VARCHAR(64) NOT NULL,
    license TEXT NOT NULL,
    license_verified BOOLEAN NOT NULL DEFAULT FALSE,
    lineage JSONB,
    model_card TEXT NOT NULL DEFAULT '',
    validation_state TEXT NOT NULL DEFAULT 'unvalidated',
    release_state TEXT NOT NULL DEFAULT 'registered' CHECK (release_state IN ('registered', 'candidate', 'promoted', 'rejected', 'rolled_back')),
    runtime_compatible BOOLEAN NOT NULL DEFAULT FALSE,
    browser_compatible BOOLEAN NOT NULL DEFAULT FALSE,
    inference_format TEXT NOT NULL DEFAULT 'unknown',
    promoted_by TEXT,
    release_history JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_forge_artifacts_user_updated ON forge_artifacts (user_id, updated_at DESC);

-- Row Level Security. Owner-only policies on every user-scoped table.
ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE project_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE saved_prompts ENABLE ROW LEVEL SECURITY;
ALTER TABLE prompt_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE workflows ENABLE ROW LEVEL SECURITY;
ALTER TABLE workflow_steps ENABLE ROW LEVEL SECURITY;
ALTER TABLE workflow_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE workflow_run_steps ENABLE ROW LEVEL SECURITY;
ALTER TABLE forge_datasets ENABLE ROW LEVEL SECURITY;
ALTER TABLE forge_experiments ENABLE ROW LEVEL SECURITY;
ALTER TABLE forge_evaluations ENABLE ROW LEVEL SECURITY;
ALTER TABLE forge_artifacts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS workspaces_owner_all ON workspaces;
CREATE POLICY workspaces_owner_all ON workspaces FOR ALL
    USING (user_id = (SELECT auth.uid())::uuid) WITH CHECK (user_id = (SELECT auth.uid())::uuid);

DROP POLICY IF EXISTS projects_owner_all ON projects;
CREATE POLICY projects_owner_all ON projects FOR ALL
    USING (user_id = (SELECT auth.uid())::uuid) WITH CHECK (user_id = (SELECT auth.uid())::uuid);

DROP POLICY IF EXISTS project_documents_owner_all ON project_documents;
CREATE POLICY project_documents_owner_all ON project_documents FOR ALL
    USING (
        EXISTS (SELECT 1 FROM projects p WHERE p.id = project_documents.project_id AND p.user_id = (SELECT auth.uid())::uuid)
        AND EXISTS (SELECT 1 FROM documents d WHERE d.id = project_documents.document_id AND d.user_id = (SELECT auth.uid())::uuid)
    )
    WITH CHECK (
        EXISTS (SELECT 1 FROM projects p WHERE p.id = project_documents.project_id AND p.user_id = (SELECT auth.uid())::uuid)
        AND EXISTS (SELECT 1 FROM documents d WHERE d.id = project_documents.document_id AND d.user_id = (SELECT auth.uid())::uuid)
    );

DROP POLICY IF EXISTS memory_entries_owner_all ON memory_entries;
CREATE POLICY memory_entries_owner_all ON memory_entries FOR ALL
    USING (
        user_id = (SELECT auth.uid())::uuid
        AND (project_id IS NULL OR EXISTS (SELECT 1 FROM projects p WHERE p.id = memory_entries.project_id AND p.user_id = (SELECT auth.uid())::uuid))
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())::uuid
        AND (project_id IS NULL OR EXISTS (SELECT 1 FROM projects p WHERE p.id = memory_entries.project_id AND p.user_id = (SELECT auth.uid())::uuid))
    );

DROP POLICY IF EXISTS saved_prompts_owner_all ON saved_prompts;
CREATE POLICY saved_prompts_owner_all ON saved_prompts FOR ALL
    USING (user_id = (SELECT auth.uid())::uuid) WITH CHECK (user_id = (SELECT auth.uid())::uuid);

DROP POLICY IF EXISTS prompt_versions_owner_all ON prompt_versions;
CREATE POLICY prompt_versions_owner_all ON prompt_versions FOR ALL
    USING (EXISTS (SELECT 1 FROM saved_prompts p WHERE p.id = prompt_versions.prompt_id AND p.user_id = (SELECT auth.uid())::uuid))
    WITH CHECK (EXISTS (SELECT 1 FROM saved_prompts p WHERE p.id = prompt_versions.prompt_id AND p.user_id = (SELECT auth.uid())::uuid));

DROP POLICY IF EXISTS workflows_owner_all ON workflows;
CREATE POLICY workflows_owner_all ON workflows FOR ALL
    USING (user_id = (SELECT auth.uid())::uuid) WITH CHECK (user_id = (SELECT auth.uid())::uuid);

DROP POLICY IF EXISTS workflow_steps_owner_all ON workflow_steps;
CREATE POLICY workflow_steps_owner_all ON workflow_steps FOR ALL
    USING (EXISTS (SELECT 1 FROM workflows w WHERE w.id = workflow_steps.workflow_id AND w.user_id = (SELECT auth.uid())::uuid))
    WITH CHECK (EXISTS (SELECT 1 FROM workflows w WHERE w.id = workflow_steps.workflow_id AND w.user_id = (SELECT auth.uid())::uuid));

DROP POLICY IF EXISTS workflow_runs_owner_all ON workflow_runs;
CREATE POLICY workflow_runs_owner_all ON workflow_runs FOR ALL
    USING (
        user_id = (SELECT auth.uid())::uuid
        AND EXISTS (SELECT 1 FROM workflows w WHERE w.id = workflow_runs.workflow_id AND w.user_id = (SELECT auth.uid())::uuid)
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())::uuid
        AND EXISTS (SELECT 1 FROM workflows w WHERE w.id = workflow_runs.workflow_id AND w.user_id = (SELECT auth.uid())::uuid)
    );

DROP POLICY IF EXISTS workflow_run_steps_owner_all ON workflow_run_steps;
CREATE POLICY workflow_run_steps_owner_all ON workflow_run_steps FOR ALL
    USING (EXISTS (SELECT 1 FROM workflow_runs r WHERE r.id = workflow_run_steps.run_id AND r.user_id = (SELECT auth.uid())::uuid))
    WITH CHECK (EXISTS (SELECT 1 FROM workflow_runs r WHERE r.id = workflow_run_steps.run_id AND r.user_id = (SELECT auth.uid())::uuid));

DROP POLICY IF EXISTS forge_datasets_owner_all ON forge_datasets;
CREATE POLICY forge_datasets_owner_all ON forge_datasets FOR ALL
    USING (user_id = (SELECT auth.uid())::uuid) WITH CHECK (user_id = (SELECT auth.uid())::uuid);

DROP POLICY IF EXISTS forge_experiments_owner_all ON forge_experiments;
CREATE POLICY forge_experiments_owner_all ON forge_experiments FOR ALL
    USING (
        user_id = (SELECT auth.uid())::uuid
        AND (dataset_id IS NULL OR EXISTS (SELECT 1 FROM forge_datasets d WHERE d.id = forge_experiments.dataset_id AND d.user_id = (SELECT auth.uid())::uuid))
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())::uuid
        AND (dataset_id IS NULL OR EXISTS (SELECT 1 FROM forge_datasets d WHERE d.id = forge_experiments.dataset_id AND d.user_id = (SELECT auth.uid())::uuid))
    );

DROP POLICY IF EXISTS forge_evaluations_owner_all ON forge_evaluations;
CREATE POLICY forge_evaluations_owner_all ON forge_evaluations FOR ALL
    USING (
        user_id = (SELECT auth.uid())::uuid
        AND (experiment_id IS NULL OR EXISTS (SELECT 1 FROM forge_experiments e WHERE e.id = forge_evaluations.experiment_id AND e.user_id = (SELECT auth.uid())::uuid))
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())::uuid
        AND (experiment_id IS NULL OR EXISTS (SELECT 1 FROM forge_experiments e WHERE e.id = forge_evaluations.experiment_id AND e.user_id = (SELECT auth.uid())::uuid))
    );

DROP POLICY IF EXISTS forge_artifacts_owner_all ON forge_artifacts;
CREATE POLICY forge_artifacts_owner_all ON forge_artifacts FOR ALL
    USING (
        user_id = (SELECT auth.uid())::uuid
        AND (experiment_id IS NULL OR EXISTS (SELECT 1 FROM forge_experiments e WHERE e.id = forge_artifacts.experiment_id AND e.user_id = (SELECT auth.uid())::uuid))
        AND (evaluation_id IS NULL OR EXISTS (SELECT 1 FROM forge_evaluations ev WHERE ev.id = forge_artifacts.evaluation_id AND ev.user_id = (SELECT auth.uid())::uuid))
    )
    WITH CHECK (
        user_id = (SELECT auth.uid())::uuid
        AND (experiment_id IS NULL OR EXISTS (SELECT 1 FROM forge_experiments e WHERE e.id = forge_artifacts.experiment_id AND e.user_id = (SELECT auth.uid())::uuid))
        AND (evaluation_id IS NULL OR EXISTS (SELECT 1 FROM forge_evaluations ev WHERE ev.id = forge_artifacts.evaluation_id AND ev.user_id = (SELECT auth.uid())::uuid))
    );

-- +goose Down
DROP TABLE IF EXISTS forge_artifacts;
DROP TABLE IF EXISTS forge_evaluations;
DROP TABLE IF EXISTS forge_experiments;
DROP TABLE IF EXISTS forge_datasets;
DROP TABLE IF EXISTS workflow_run_steps;
DROP TABLE IF EXISTS workflow_runs;
DROP TABLE IF EXISTS workflow_steps;
DROP TABLE IF EXISTS workflows;
DROP TABLE IF EXISTS prompt_versions;
DROP TABLE IF EXISTS saved_prompts;
DROP TABLE IF EXISTS memory_entries;
DROP TABLE IF EXISTS project_documents;
ALTER TABLE conversations DROP COLUMN IF EXISTS project_id;
DROP TABLE IF EXISTS projects;
DROP TABLE IF EXISTS workspaces;
ALTER TABLE user_preferences DROP COLUMN IF EXISTS memory_enabled;
ALTER TABLE user_preferences DROP COLUMN IF EXISTS default_model;
ALTER TABLE user_preferences DROP COLUMN IF EXISTS default_response_mode;
ALTER TABLE profiles DROP COLUMN IF EXISTS onboarding_completed;
