-- +goose Up
-- Opt-in transcript history. Audio bytes are never stored in this table or in
-- a bucket. Rows belong to one user and are removed with the profile.
--
-- RLS: enabled below. The backend uses a privileged service-role connection
-- and checks ownership in application code. These policies protect any future
-- user-scoped direct database access.

CREATE TABLE IF NOT EXISTS audio_transcriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    transcript TEXT NOT NULL,
    model TEXT NOT NULL,
    provider TEXT NOT NULL,
    language TEXT,
    duration_ms INTEGER,
    size_bytes BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_audio_transcriptions_user_created
    ON audio_transcriptions (user_id, created_at DESC);

ALTER TABLE audio_transcriptions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS audio_transcriptions_owner_select ON audio_transcriptions;
CREATE POLICY audio_transcriptions_owner_select
    ON audio_transcriptions FOR SELECT
    USING (auth.uid() = user_id);

DROP POLICY IF EXISTS audio_transcriptions_owner_insert ON audio_transcriptions;
CREATE POLICY audio_transcriptions_owner_insert
    ON audio_transcriptions FOR INSERT
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS audio_transcriptions_owner_update ON audio_transcriptions;
CREATE POLICY audio_transcriptions_owner_update
    ON audio_transcriptions FOR UPDATE
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

DROP POLICY IF EXISTS audio_transcriptions_owner_delete ON audio_transcriptions;
CREATE POLICY audio_transcriptions_owner_delete
    ON audio_transcriptions FOR DELETE
    USING (auth.uid() = user_id);

-- +goose Down
DROP TABLE IF EXISTS audio_transcriptions;
