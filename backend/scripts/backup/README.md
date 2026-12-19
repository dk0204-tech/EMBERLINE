# Emberline PostgreSQL Backup and Restore Scripts

This directory contains PowerShell scripts for backing up, verifying, inspecting, and restoring the Emberline PostgreSQL database.

## Scripts

| Script | Purpose |
|--------|---------|
| `backup-postgres.ps1` | Create a verified PostgreSQL custom-format backup |
| `verify-backup.ps1` | Verify backup integrity against metadata |
| `inspect-backup.ps1` | Generate an object inventory from a backup archive |
| `restore-postgres.ps1` | Restore a backup into a disposable local test database |

## Prerequisites

- PostgreSQL 17 client tools (`pg_dump`, `pg_restore`, `psql`) installed
- PowerShell 5.1 or later
- No Docker or WSL required

## Environment Variables

Set these before running the scripts:

```powershell
# Option 1: Single connection URI (recommended)
$env:DATABASE_URL = "postgresql://user:password@host:port/database"

# Option 2: Individual variables
$env:PGHOST = "127.0.0.1"
$env:PGPORT = "5432"
$env:PGDATABASE = "emberline"
$env:PGUSER = "postgres"
$env:PGPASSWORD = "your-password"

# Optional: PostgreSQL binary directory
$env:PG_BIN_DIR = "C:\Program Files\PostgreSQL\17\bin"
```

## Usage

### Create a backup

```powershell
cd backend\scripts\backup
.\backup-postgres.ps1
.\backup-postgres.ps1 -OutputDir C:\backups\emberline -Force
.\backup-postgres.ps1 -Scope full-database
```

### Verify a backup

```powershell
.\verify-backup.ps1 -BackupFile C:\backups\emberline\emberline-backup-2026-12-19.dump
```

### Inspect a backup

```powershell
.\inspect-backup.ps1 -BackupFile C:\backups\emberline\emberline-backup-2026-12-19.dump
.\inspect-backup.ps1 -BackupFile backup.dump -OutputFile inventory.json
```

### Restore to a test database

```powershell
.\restore-postgres.ps1 -BackupFile backup.dump -TestDatabase emberline_restore_test
.\restore-postgres.ps1 -BackupFile backup.dump -TestDatabase emberline_restore_test -Force
```

## Safety Rules

1. **Never run against production** without explicit authorization.
2. **Restore only to test databases** with `test`, `restore`, or `disposable` in the name.
3. **Remote hosts** require `-SafeTestMode` flag.
4. **Passwords** are passed via environment variables, never as command-line arguments.
5. **Previous backups** are never deleted on failure.
6. **Overwrite** requires explicit `-Force` flag.

## Backup Scope

The default backup scope is `public-schema`, which includes:
- All 13 public application tables
- Table data
- Functions, indexes, constraints
- RLS policies and enable statements
- Sequences, triggers, comments

**Not included** (Supabase-managed):
- `auth` schema (Supabase Auth users and sessions)
- `storage` schema and objects (use Supabase Dashboard)
- Supabase-managed extensions (pgvector, etc.)
- Supabase project configuration and secrets

See `docs/operations/BACKUP_SCOPE.md` for full details.

## Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | General failure or verification failure |
| 2 | Restore completed with errors |

## Files Generated

| File | Description |
|------|-------------|
| `*.dump` | PostgreSQL custom-format archive |
| `*.json` | Machine-readable metadata report |
| `restore-reports/*.json` | Restore operation reports |
| `restore-reports/*.log` | Restore operation logs |
