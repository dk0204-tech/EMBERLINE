# Emberline Backup and Recovery

## Overview

This document describes the backup and disaster recovery procedures for the Emberline application. Emberline uses Supabase PostgreSQL 17 (Free plan) as its database, Supabase Auth for identity, and Supabase Storage for generated images.

**Critical:** A public-schema PostgreSQL dump is NOT a complete Supabase project backup. It does not include Auth users, Storage objects, or Supabase-managed configuration.

## Quick Reference

| Task | Command |
|------|---------|
| Create backup | `.\backup-postgres.ps1` |
| Verify backup | `.\verify-backup.ps1 -BackupFile <path>` |
| Inspect backup | `.\inspect-backup.ps1 -BackupFile <path>` |
| Restore to test | `.\restore-postgres.ps1 -BackupFile <path> -TestDatabase emberline_restore_test` |

## Backup Procedure

### Prerequisites

1. PostgreSQL 17 client tools installed (`pg_dump`, `pg_restore`, `psql`)
2. PowerShell 5.1 or later
3. Environment variables configured (see below)
4. No Docker or WSL required

### Environment Setup

```powershell
# Set connection (use your actual values, never commit them)
$env:DATABASE_URL = "postgresql://user:password@host:port/database"
$env:PG_BIN_DIR = "C:\Program Files\PostgreSQL\17\bin"
```

### Create a Backup

```powershell
cd backend\scripts\backup
.\backup-postgres.ps1
```

The script will:
1. Read connection parameters from environment variables
2. Run `pg_dump` with custom format
3. Capture the exit code
4. Verify the archive with `pg_restore --list`
5. Calculate SHA-256 hash
6. Generate a metadata JSON report
7. Use temporary files for atomic finalization
8. Never delete previous backups on failure

### Backup Options

```powershell
# Custom output directory
.\backup-postgres.ps1 -OutputDir C:\backups\emberline

# Allow overwrite
.\backup-postgres.ps1 -Force

# Full database (not just public schema)
.\backup-postgres.ps1 -Scope full-database
```

### Backup Output Files

| File | Description |
|------|-------------|
| `emberline-backup-YYYY-MM-DD-HHMMSS.dump` | PostgreSQL custom-format archive |
| `emberline-backup-YYYY-MM-DD-HHMMSS.json` | Metadata report with SHA-256, size, version, scope |

## Verification Procedure

### Verify a Backup

```powershell
.\verify-backup.ps1 -BackupFile C:\backups\emberline\emberline-backup-2026-12-19.dump
```

The script checks:
1. File exists
2. File size is nonzero
3. SHA-256 matches metadata
4. File size matches metadata
5. `pg_restore` can read the archive
6. Public schema present
7. All 13 expected tables present
8. Expected data entries present (13)
9. Archive is not truncated
10. Functions present
11. Indexes present
12. Constraints present
13. RLS policies present

### Inspect a Backup

```powershell
.\inspect-backup.ps1 -BackupFile C:\backups\emberline\emberline-backup-2026-12-19.dump
.\inspect-backup.ps1 -BackupFile backup.dump -OutputFile inventory.json
```

Generates an inventory of all objects in the archive.

## Restore Procedure

### Safety Rules

1. **Only restore to disposable test databases.** The database name must contain `test`, `restore`, or `disposable`.
2. **Production hostnames are rejected.** Supabase, Render, and Vercel hosts are blocked.
3. **Remote hosts require `-SafeTestMode`.** Local hosts (127.0.0.1, localhost) are allowed by default.
4. **Confirmation required** before dropping an existing database (unless `-Force` is used).
5. **Never silently overwrite** an existing database.

### Restore to a Test Database

```powershell
.\restore-postgres.ps1 -BackupFile backup.dump -TestDatabase emberline_restore_test
```

The script will:
1. Validate the restore target (safety checks)
2. Check PostgreSQL version compatibility
3. Check if the database exists (prompt for confirmation if so)
4. Create the test database
5. Run `pg_restore`
6. Capture all output and exit codes
7. Generate a restore report

### Supabase Auth Compatibility

The public schema contains foreign keys referencing `auth.users(id)`. In standalone PostgreSQL, this table does not exist. To test structural restore:

1. Apply the compatibility fixture first (test-only):
   ```powershell
   psql -d emberline_restore_test -f supabase-auth-compat.sql
   ```
2. Then run `pg_restore`.

**Important:** This fixture creates a MINIMAL, SYNTHETIC `auth.users` table. It does NOT restore Supabase Auth. Real user identities, sessions, and tokens are NOT recoverable from a public-schema dump.

### Post-Restore Verification

After restoring, verify:

```sql
-- Table count
SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public';
-- Expected: 13

-- Row counts
SELECT 'profiles' as table_name, count(*) as rows FROM profiles
UNION ALL SELECT 'conversations', count(*) FROM conversations
UNION ALL SELECT 'messages', count(*) FROM messages
-- ... (all 13 tables)

-- RLS status
SELECT schemaname, tablename, rowsecurity, forcerowsecurity
FROM pg_tables WHERE schemaname = 'public';

-- Policy count
SELECT count(*) FROM pg_policies WHERE schemaname = 'public';
-- Expected: 8

-- Functions
SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace;
-- Expected: handle_new_user, rls_auto_enable
```

## Supabase Auth Recovery

Supabase Auth users are NOT included in a public-schema dump. To recover Auth:

1. Export users from Supabase Dashboard (Auth → Users → Export)
2. Or use Supabase CLI: `supabase db dump --role-only`
3. Re-create users in the new Supabase project
4. Users must reset passwords (password hashes cannot be exported)

**Limitation:** Sessions and tokens cannot be backed up. Users must re-authenticate.

## Supabase Storage Recovery

Generated images in the `generated-images` bucket are NOT in the PostgreSQL dump.

### Backup Storage

1. Open Supabase Dashboard → Storage → `generated-images`
2. Download all files (preserve `<user_id>/<filename>` structure)
3. Store in a separate backup location
4. Document bucket configuration (public/private, RLS policies)

### Restore Storage

1. Create a new `generated-images` bucket in the target Supabase project
2. Upload all files preserving folder structure
3. Configure bucket as private
4. Apply Storage RLS policies

## Secret Handling

1. **Never commit** backup files, dumps, or environment files to Git
2. **Never hardcode** credentials in scripts
3. **Use environment variables** for connection parameters
4. **Rotate credentials** if previously exposed
5. **Store backups** in a secure, off-device location
6. **Encrypt backups** at rest (recommended)

## .gitignore Rules

The following patterns must be in `.gitignore`:

```
*.dump
*.backup
*.sql.gz
backups/
Emberline-Backups/
restore-reports/
*.json.bak
```

## Retention Policy

| Backup Type | Retention | Verification |
|-------------|-----------|--------------|
| Daily manual | 7 days | Automated (script) |
| Weekly verified | 4 weeks | Manual review |
| Monthly drill | 3 months | Full restore test |
| Off-device copy | Indefinite | Quarterly check |

## Recovery Time and Point Objectives

| Metric | Target |
|--------|--------|
| RTO (public schema) | 2 hours |
| RTO (complete project) | 8 hours |
| RPO (daily backup) | 24 hours |

## Troubleshooting

### pg_dump fails with connection error
- Check `DATABASE_URL` or `PG*` variables
- Verify network access to Supabase
- Check if IP is allowlisted in Supabase

### pg_restore fails with "role does not exist"
- This is expected for Supabase-managed roles
- Use `--no-owner --no-privileges` flags
- Some objects may fail; document them

### Foreign key constraint fails (auth.users)
- Apply the compatibility fixture first (test-only)
- Or use `--data-only` restore and handle constraints separately
- Document unresolved FKs

### RLS policies not restored
- Check if RLS enable statements are in the archive
- Verify with `pg_restore --list | grep POLICY`
- Re-apply migrations if needed

## Related Documents

- [BACKUP_SCOPE.md](BACKUP_SCOPE.md) — What is and is not backed up
- [DISASTER_RECOVERY_CHECKLIST.md](DISASTER_RECOVERY_CHECKLIST.md) — Step-by-step recovery checklist
- [docs/DEPLOYMENT.md](../DEPLOYMENT.md) — Deployment procedures
- [docs/RELEASE_CHECKLIST.md](../RELEASE_CHECKLIST.md) — Release checklist
- [docs/SECURITY.md](../SECURITY.md) — Security practices
