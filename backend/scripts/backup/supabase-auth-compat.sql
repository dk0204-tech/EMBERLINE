-- ============================================================================
-- SUPABASE AUTH COMPATIBILITY FIXTURE — TEST ONLY
-- ============================================================================
--
-- WARNING: This file creates a MINIMAL, SYNTHETIC auth.users table for
-- STRUCTURAL RESTORE TESTING ONLY. It does NOT restore Supabase Auth.
--
-- PURPOSE:
--   The Emberline public schema contains foreign keys referencing auth.users(id).
--   When restoring a production dump into standalone PostgreSQL (without Supabase),
--   these foreign keys fail because auth.users does not exist.
--   This fixture creates a minimal auth.users table so that the public schema
--   can be structurally restored and tested.
--
-- LIMITATIONS:
--   - This is NOT a Supabase Auth recovery. Real Supabase Auth users, sessions,
--     tokens, and identity providers are NOT included in PostgreSQL dumps.
--   - Synthetic UUIDs in this table do NOT correspond to real Supabase Auth users.
--   - Foreign keys will be satisfied structurally but the referenced users
--     do not exist in any real identity system.
--   - RLS policies that depend on auth.uid() will return NULL in standalone
--     PostgreSQL unless auth.uid() is also mocked.
--   - NEVER use this fixture in production. NEVER claim it restores Supabase Auth.
--
-- USAGE:
--   Run this SQL against a DISPOSABLE test database BEFORE running pg_restore:
--     psql -d emberline_restore_test -f supabase-auth-compat.sql
--
--   Then run pg_restore with --no-owner --no-privileges.
--
-- ============================================================================

-- Create isolated auth schema (test-only)
CREATE SCHEMA IF NOT EXISTS auth;

-- Create minimal auth.users table for structural compatibility
-- This table mimics the Supabase auth.users structure minimally
CREATE TABLE IF NOT EXISTS auth.users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT,
    encrypted_password TEXT,
    email_confirmed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    raw_app_meta_data JSONB DEFAULT '{}'::jsonb,
    raw_user_meta_data JSONB DEFAULT '{}'::jsonb,
    is_super_admin BOOLEAN DEFAULT false,
    role TEXT DEFAULT 'authenticated'
);

-- Create auth.uid() function for RLS compatibility testing
-- Returns NULL by default (no authenticated user in standalone mode)
CREATE OR REPLACE FUNCTION auth.uid() RETURNS UUID AS $$
BEGIN
    RETURN NULLIF(current_setting('app.current_user_id', true), '')::UUID;
EXCEPTION
    WHEN OTHERS THEN
        RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;

-- Grant usage on auth schema (test-only, for non-superuser roles)
-- DO NOT apply these grants in production
-- GRANT USAGE ON SCHEMA auth TO public;
-- GRANT SELECT ON auth.users TO public;

-- Mark this database as using compatibility mode
COMMENT ON SCHEMA auth IS 'TEST-ONLY Supabase Auth compatibility schema. Not for production use.';

-- ============================================================================
-- END OF COMPATIBILITY FIXTURE
-- ============================================================================
-- REMINDER: This fixture enables STRUCTURAL restore testing only.
-- It does NOT recover Supabase Auth identities, sessions, or tokens.
-- ============================================================================
