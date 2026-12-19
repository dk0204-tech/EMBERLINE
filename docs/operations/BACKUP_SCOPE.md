# Emberline Backup Scope

## What Is Backed Up

A standard Emberline backup (public-schema scope) includes:

### Application Tables (13)

| Table | Purpose |
|-------|---------|
| `profiles` | User profile data (id references auth.users) |
| `conversations` | Chat conversation metadata |
| `messages` | Chat message content |
| `generated_images` | Generated image metadata (not the image files) |
| `user_preferences` | User settings and preferences |
| `usage_records` | Usage tracking records |
| `rate_counters` | Rate limiting counters |
| `documents` | Uploaded document metadata |
| `document_chunks` | Document text chunks for retrieval |
| `image_backfill` | Image backfill job records |
| `image_leases` | Image generation lease records |
| `generation_requests` | Image generation request records |
| `deletion_jobs` | Account deletion job records |

### Database Objects

- Table definitions (columns, types, defaults, NOT NULL)
- Primary key constraints
- Foreign key constraints
- Unique constraints
- Check constraints
- Indexes (including those created by constraints)
- Functions (e.g., `handle_new_user()`, `rls_auto_enable()`)
- RLS enable statements
- RLS policies (8 application policies)
- Sequences
- Triggers
- Comments
- Default values

### Data

- All row data in the 13 public tables
- Total expected rows: 74 (as of 2026-12-19)

## What Is NOT Backed Up

### Supabase Auth (Critical Gap)

| Item | Recovery Method |
|------|-----------------|
| `auth.users` table | Supabase Dashboard export or Auth API |
| User sessions and tokens | Cannot be backed up; users must re-authenticate |
| Identity providers (OAuth) | Supabase project configuration |
| Password hashes | Supabase-managed; not in pg_dump |
| Auth triggers and functions | Supabase-managed |

**Impact:** A public-schema dump alone does NOT restore user identity. Users would need to re-register or use Supabase Auth recovery procedures.

### Supabase Storage

| Item | Recovery Method |
|------|-----------------|
| `generated-images` bucket objects | Supabase Dashboard download or Storage API |
| Storage bucket configuration | Supabase Dashboard |
| Storage RLS policies | Supabase Dashboard or SQL |

**Impact:** Generated image files are NOT in the PostgreSQL dump. Only metadata in `generated_images` table is backed up. Image files must be backed up separately.

### Supabase-Managed Infrastructure

| Item | Recovery Method |
|------|-----------------|
| Extensions (pgvector, etc.) | Supabase Dashboard or SQL |
| Database settings and parameters | Supabase Dashboard |
| Connection pooling configuration | Supabase Dashboard |
| Row-level security at project level | Supabase Dashboard |
| API keys and secrets | Supabase Dashboard (rotate on recovery) |
| Edge Functions | Separate deployment |
| Realtime configuration | Supabase Dashboard |

### Application Configuration

| Item | Recovery Method |
|------|-----------------|
| Environment variables | Render/Vercel dashboard |
| API keys (xAI, Gemini, etc.) | Provider dashboards |
| Deployment configuration | render.yaml, Vercel settings |
| Frontend build artifacts | Rebuild from source |

### Frontend and Backend Code

| Item | Recovery Method |
|------|-----------------|
| Source code | Git repository |
| Dependencies | package.json, requirements.txt |
| Build artifacts | Rebuild |

## Recovery Scopes

### 1. Application Public-Schema Recovery

**What:** Restore all 13 public tables with data, functions, indexes, constraints, RLS.

**How:** Use `restore-postgres.ps1` with a public-schema dump.

**Limitations:** Foreign keys to `auth.users` will fail unless compatibility fixture is applied first. RLS policies referencing `auth.uid()` will return NULL.

**Feasible in standalone PostgreSQL:** Yes (with compatibility fixture).

### 2. Supabase Auth Recovery

**What:** Restore user identities, sessions, and auth configuration.

**How:** Supabase Dashboard Auth export, or Supabase CLI `supabase db dump --role-only`.

**Limitations:** Cannot be done via pg_dump of public schema. Requires Supabase-specific tools and project access.

**Feasible in standalone PostgreSQL:** No.

### 3. Supabase Storage Recovery

**What:** Restore generated image files in the `generated-images` bucket.

**How:** Supabase Dashboard Storage download, or Storage API.

**Limitations:** Not in PostgreSQL dump. Must be backed up separately.

**Feasible in standalone PostgreSQL:** No (storage is object storage, not PostgreSQL).

### 4. Complete Supabase Project Recovery

**What:** Full recovery of database, auth, storage, and configuration.

**How:** Supabase project backup (if on Pro plan) or manual export of all components.

**Limitations:** Free plan has no automated backups. Requires multiple manual steps.

**Feasible in standalone PostgreSQL:** No. Requires Supabase project.

## Backup Files

| File Pattern | Description |
|-------------|-------------|
| `emberline-backup-YYYY-MM-DD-HHMMSS.dump` | PostgreSQL custom-format archive |
| `emberline-backup-YYYY-MM-DD-HHMMSS.json` | Machine-readable metadata report |
| `restore-reports/restore-YYYYMMDDHHMMSS.json` | Restore operation report |
| `restore-reports/restore-YYYYMMDDHHMMSS.log` | Restore operation log |

## Storage Recovery Inventory

The `generated-images` bucket must be included in the Storage recovery inventory:

| Item | Location | Backup Method |
|------|----------|---------------|
| Image files | Supabase Storage `generated-images` bucket | Supabase Dashboard download |
| Folder structure | `<user_id>/<filename>` | Preserve during download |
| Bucket configuration | Supabase Dashboard | Document settings |
| Storage RLS policies | Supabase Dashboard | Export or screenshot |

## Important Notes

1. **A public-schema dump is NOT a complete Supabase project backup.**
2. **Always back up Storage objects separately.**
3. **Always document the Supabase project configuration.**
4. **Test restores regularly** against a disposable database.
5. **Never store backups in Git.**
