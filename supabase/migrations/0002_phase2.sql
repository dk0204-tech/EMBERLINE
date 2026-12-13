-- Phase 2: durable rate limits, document retrieval and image object storage.
-- Safe to run after 0001_init.sql. Existing rows are preserved.

begin;

-- ---------------------------------------------------------------- rate limits
create table if not exists public.rate_counters (
  bucket text primary key,
  count integer not null default 0,
  expires_at bigint not null
);
alter table public.rate_counters enable row level security;
-- No policies: only the service role (backend) may touch these counters.

-- ------------------------------------------------------------- image metadata
alter table public.generated_images add column if not exists provider text not null default 'cloudflare';
alter table public.generated_images add column if not exists status text not null default 'completed';
alter table public.generated_images add column if not exists error text;
alter table public.generated_images add column if not exists idempotency_key text;
alter table public.generated_images add column if not exists completed_at timestamptz;

do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'generated_images_status_check'
  ) then
    alter table public.generated_images
      add constraint generated_images_status_check
      check (status in ('pending', 'processing', 'completed', 'failed', 'cancelled'));
  end if;
end $$;

create unique index if not exists uq_generated_images_idempotency
  on public.generated_images (user_id, idempotency_key)
  where idempotency_key is not null;

-- The legacy base64 column is intentionally retained here. It is only
-- removed by 0004_drop_legacy_image_base64.sql after the backfill and
-- verification in scripts/backfill_images.py has completed.

update public.generated_images
  set completed_at = created_at
  where completed_at is null and status = 'completed';

-- ------------------------------------------------------------- storage policy
drop policy if exists "images bucket owner delete" on storage.objects;
create policy "images bucket owner delete" on storage.objects
  for delete using (
    bucket_id = 'generated-images' and (storage.foldername(name))[1] = auth.uid()::text
  );

drop policy if exists "images bucket owner update" on storage.objects;
create policy "images bucket owner update" on storage.objects
  for update using (
    bucket_id = 'generated-images' and (storage.foldername(name))[1] = auth.uid()::text
  );

-- ---------------------------------------------------------------- documents
create table if not exists public.documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  filename text not null check (char_length(filename) <= 160),
  mime text not null,
  page_count integer not null default 1 check (page_count > 0),
  char_count integer not null default 0,
  chunk_count integer not null default 0,
  created_at timestamptz not null default now()
);
create index if not exists ix_documents_user_created on public.documents (user_id, created_at desc);

create table if not exists public.document_chunks (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null references public.documents(id) on delete cascade,
  page integer not null default 1 check (page > 0),
  chunk_index integer not null default 0,
  content text not null,
  created_at timestamptz not null default now()
);
create index if not exists ix_document_chunks_document_page
  on public.document_chunks (document_id, page, chunk_index);
create index if not exists ix_document_chunks_fts
  on public.document_chunks using gin (to_tsvector('english', content));

alter table public.documents enable row level security;
alter table public.document_chunks enable row level security;

drop policy if exists "documents own rows" on public.documents;
create policy "documents own rows" on public.documents
  for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "document chunks own rows" on public.document_chunks;
create policy "document chunks own rows" on public.document_chunks
  for all using (
    exists (
      select 1 from public.documents d
      where d.id = document_id and d.user_id = auth.uid()
    )
  ) with check (
    exists (
      select 1 from public.documents d
      where d.id = document_id and d.user_id = auth.uid()
    )
  );

commit;
