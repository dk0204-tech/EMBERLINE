-- +goose Up
-- Phase 11.3.2 durable web-search accounting.
--
-- web_search_usage stores monthly credit counters per provider, billing period
-- and user scope. user_key is a stored generated column so the primary key is
-- a conventional PostgreSQL primary key (no expression index in a constraint).
-- Reservations are stored separately so crashes, retries and duplicate request
-- IDs can be reconciled without double counting. These tables are server-owned:
-- RLS is enabled with no policies (default deny) so Supabase anon/authenticated
-- clients cannot read or modify counters. The backend owns the tables and
-- continues to use them; service_role bypasses RLS.

CREATE TABLE IF NOT EXISTS web_search_usage (
    provider TEXT NOT NULL,
    billing_period TEXT NOT NULL,
    user_id TEXT,
    user_key TEXT GENERATED ALWAYS AS (COALESCE(user_id, '__global__')) STORED NOT NULL,
    reserved_credits INTEGER NOT NULL DEFAULT 0 CHECK (reserved_credits >= 0),
    settled_credits INTEGER NOT NULL DEFAULT 0 CHECK (settled_credits >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, billing_period, user_key)
);

CREATE TABLE IF NOT EXISTS web_search_reservations (
    reservation_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    provider TEXT NOT NULL,
    billing_period TEXT NOT NULL,
    user_id TEXT,
    user_key TEXT GENERATED ALWAYS AS (COALESCE(user_id, '__global__')) STORED NOT NULL,
    estimated_credits INTEGER NOT NULL CHECK (estimated_credits >= 0),
    actual_credits INTEGER CHECK (actual_credits IS NULL OR actual_credits >= 0),
    status TEXT NOT NULL CHECK (status IN ('RESERVED', 'SETTLED', 'ROLLED_BACK', 'UNKNOWN')),
    estimate_reason TEXT,
    reconciliation_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    settled_at TIMESTAMPTZ,
    rolled_back_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_web_search_reservations_period_status
    ON web_search_reservations (provider, billing_period, status);

CREATE INDEX IF NOT EXISTS ix_web_search_reservations_created
    ON web_search_reservations (created_at);

ALTER TABLE web_search_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE web_search_reservations ENABLE ROW LEVEL SECURITY;

-- +goose Down
DROP INDEX IF EXISTS ix_web_search_reservations_created;
DROP INDEX IF EXISTS ix_web_search_reservations_period_status;
DROP TABLE IF EXISTS web_search_reservations;
DROP TABLE IF EXISTS web_search_usage;
