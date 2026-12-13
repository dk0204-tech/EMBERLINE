-- Phase 2b: safe staging, leases, cancellation and deletion jobs.
-- Apply after 0001_init.sql and 0002_phase2.sql. No image bytes are dropped here.

begin;

-- Keep legacy image bytes until the backfill is verified. 0002 previously
-- dropped this column; this block restores it only if it is still missing, so
-- the application can read legacy rows during the transition.
alter table public.generated_images add column if not exists image_base64 text;
alter table public.generated_images add column if not exists request_fingerprint text;
alter table public.generated_images add column if not exists storage_sha256 text;
alter table public.generated_images add column if not exists storage_bytes bigint;

create table if not exists public.image_backfill (
  image_id uuid primary key references public.generated_images(id) on delete cascade,
  status text not null default 'pending'
    check (status in ('pending', 'copied', 'verified', 'failed', 'skipped')),
  storage_path text,
  sha256 text,
  bytes bigint,
  error text,
  attempts integer not null default 0,
  updated_at timestamptz not null default now()
);
alter table public.image_backfill enable row level security;
-- Service role only. No user policy.

create table if not exists public.image_leases (
  lease_id uuid primary key default gen_random_uuid(),
  scope text not null,
  user_id uuid,
  expires_at bigint not null,
  created_at timestamptz not null default now()
);
create index if not exists ix_image_leases_scope_expiry
  on public.image_leases (scope, expires_at);
alter table public.image_leases enable row level security;

create table if not exists public.generation_requests (
  request_id text primary key,
  user_id uuid not null,
  conversation_id uuid,
  status text not null default 'running'
    check (status in ('running', 'completed', 'cancelled', 'failed')),
  cancelled boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists ix_generation_requests_user
  on public.generation_requests (user_id, created_at desc);
alter table public.generation_requests enable row level security;

create table if not exists public.deletion_jobs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'storage_pending', 'auth_pending', 'completed', 'failed')),
  attempts integer not null default 0,
  storage_paths jsonb,
  last_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  completed_at timestamptz
);
create unique index if not exists uq_deletion_jobs_active
  on public.deletion_jobs (user_id)
  where status <> 'completed';
alter table public.deletion_jobs enable row level security;

-- Document de-duplication by content hash, scoped to the owner.
alter table public.documents add column if not exists content_hash text;
create unique index if not exists uq_documents_user_hash
  on public.documents (user_id, content_hash)
  where content_hash is not null;

-- Chat image attachments use the same private bucket under <user>/chat/.
drop policy if exists "images bucket owner chat insert" on storage.objects;
create policy "images bucket owner chat insert" on storage.objects
  for insert with check (
    bucket_id = 'generated-images' and (storage.foldername(name))[1] = auth.uid()::text
  );

commit;
