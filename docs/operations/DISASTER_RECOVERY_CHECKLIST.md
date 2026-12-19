# Emberline Disaster Recovery Checklist

## Pre-Recovery Requirements

- [ ] Database password has been rotated (if previously exposed)
- [ ] Backup file is available and verified (SHA-256 matches)
- [ ] PostgreSQL 17 client tools are installed
- [ ] A disposable test database is available
- [ ] Supabase project access is available (for Auth/Storage recovery)
- [ ] Application source code is available (Git)
- [ ] Deployment configuration is documented

## Phase 1: Backup Verification

- [ ] Backup file exists at known location
- [ ] File size is nonzero
- [ ] SHA-256 matches recorded hash
- [ ] `pg_restore --list` succeeds
- [ ] Expected 13 tables present
- [ ] Expected 13 data entries present
- [ ] Functions present (2 expected)
- [ ] Indexes present (12 expected)
- [ ] Constraints present (13 PK, 9 FK expected)
- [ ] RLS policies present (8 expected)

## Phase 2: Structural Restore Test

- [ ] Create disposable test database (e.g., `emberline_restore_test`)
- [ ] Apply Supabase Auth compatibility fixture if needed (test-only)
- [ ] Run `pg_restore` against test database
- [ ] Verify all 13 tables exist
- [ ] Verify all 74 rows restored
- [ ] Verify all functions exist
- [ ] Verify all indexes exist
- [ ] Verify all constraints exist
- [ ] Verify RLS is enabled on all 13 tables
- [ ] Verify all 8 policies exist
- [ ] Document any failures or warnings

## Phase 3: Supabase Auth Recovery

- [ ] Export Auth users from Supabase Dashboard
- [ ] Document user count and identities
- [ ] Plan user re-registration or identity migration
- [ ] Verify Auth configuration (Site URL, redirect URLs)
- [ ] Test Auth flow after recovery

## Phase 4: Supabase Storage Recovery

- [ ] Download all objects from `generated-images` bucket
- [ ] Verify folder structure (`<user_id>/<filename>`)
- [ ] Document bucket configuration
- [ ] Restore objects to new bucket if needed
- [ ] Verify signed URL generation works

## Phase 5: Application Recovery

- [ ] Deploy backend to Render (or alternative)
- [ ] Deploy frontend to Vercel (or alternative)
- [ ] Configure environment variables
- [ ] Run database migrations in order
- [ ] Verify health endpoints
- [ ] Test chat, documents, images, audio
- [ ] Test Auth flow (sign-up, sign-in, password reset)
- [ ] Test RLS isolation (non-superuser role)

## Phase 6: Post-Recovery Verification

- [ ] All 13 public tables exist and have correct schema
- [ ] Row counts match baseline (74 total)
- [ ] Functions exist and have correct definitions
- [ ] RLS enabled on all 13 tables
- [ ] All 8 policies exist with correct expressions
- [ ] Foreign keys are valid or explicitly documented as unresolved
- [ ] Application health check passes
- [ ] User can sign in and access data
- [ ] Generated images are accessible
- [ ] Document retrieval works

## Phase 7: Post-Recovery Documentation

- [ ] Document recovery date and time
- [ ] Document recovery scope (what was recovered)
- [ ] Document any data loss or limitations
- [ ] Update backup metadata with recovery notes
- [ ] Schedule follow-up verification

## Failure Handling

### If backup verification fails:
1. Do not proceed with restore
2. Identify the failure (corrupt file, wrong hash, missing objects)
3. Obtain a new backup from production
4. Re-verify before proceeding

### If restore fails:
1. Capture all error output
2. Check PostgreSQL version compatibility
3. Check for missing extensions or schemas
4. Apply compatibility fixtures if needed (test-only)
5. Document unresolved issues
6. Do not claim successful restore

### If RLS verification fails:
1. Do not enable application access
2. Check policy definitions against authoritative schema
3. Re-apply migrations if needed
4. Verify with non-superuser role
5. Document any deviations

## Emergency Contacts

| Role | Responsibility |
|------|---------------|
| Database Owner | Backup verification, restore authorization |
| Application Owner | Deployment, configuration, testing |
| Security Reviewer | Credential rotation, access control |

## Recovery Time Objectives

| Scope | RTO Target |
|-------|-----------|
| Public schema (structural) | 1 hour |
| Public schema (with data) | 2 hours |
| Supabase Auth recovery | 4 hours (depends on Supabase) |
| Supabase Storage recovery | 2 hours (depends on object count) |
| Complete project recovery | 8 hours |

## Recovery Point Objectives

| Backup Type | RPO |
|-------------|-----|
| Daily manual backup | 24 hours |
| Weekly verified backup | 7 days |
| Monthly restore drill | 30 days |
