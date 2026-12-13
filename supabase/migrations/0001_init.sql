-- Emberline initial schema for Supabase (PostgreSQL 15+).
-- Run in the Supabase SQL editor or with `supabase db push`.

create extension if not exists pgcrypto;

-- Profiles mirror auth.users. The backend writes with the service role.
create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text,
  display_name text check (char_length(display_name) <= 120),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
  insert into public.profiles (id, email)
  values (new.id, new.email)
  on conflict (id) do update set email = excluded.email;
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

create table if not exists public.conversations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  title text not null default 'New conversation' check (char_length(title) <= 160),
  model text,
  archived boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists ix_conversations_user_updated on public.conversations (user_id, updated_at desc);

create table if not exists public.messages (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references public.conversations(id) on delete cascade,
  role text not null check (role in ('user', 'assistant')),
  content text not null default '',
  attachments jsonb,
  model text,
  created_at timestamptz not null default now()
);
create index if not exists ix_messages_conversation on public.messages (conversation_id, created_at);

create table if not exists public.generated_images (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  prompt text not null,
  model text not null,
  mime text not null default 'image/jpeg',
  width integer not null default 1024,
  height integer not null default 1024,
  storage_path text,
  image_base64 text,
  created_at timestamptz not null default now()
);
create index if not exists ix_generated_images_user_created on public.generated_images (user_id, created_at desc);

create table if not exists public.user_preferences (
  user_id uuid primary key references public.profiles(id) on delete cascade,
  ball_preset text not null default 'ember',
  animation_quality text not null default 'auto',
  reduced_motion boolean not null default false,
  theme text not null default 'dark',
  updated_at timestamptz not null default now()
);

create table if not exists public.usage_records (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  kind text not null,
  provider text not null,
  model text not null,
  created_at timestamptz not null default now()
);
create index if not exists ix_usage_records_user on public.usage_records (user_id, created_at desc);

-- Row Level Security: each user can only touch their own rows.
alter table public.profiles enable row level security;
alter table public.conversations enable row level security;
alter table public.messages enable row level security;
alter table public.generated_images enable row level security;
alter table public.user_preferences enable row level security;
alter table public.usage_records enable row level security;

drop policy if exists "profiles own row" on public.profiles;
create policy "profiles own row" on public.profiles
  for all using (auth.uid() = id) with check (auth.uid() = id);

drop policy if exists "conversations own rows" on public.conversations;
create policy "conversations own rows" on public.conversations
  for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "messages own rows" on public.messages;
create policy "messages own rows" on public.messages
  for all using (
    exists (
      select 1 from public.conversations c
      where c.id = conversation_id and c.user_id = auth.uid()
    )
  ) with check (
    exists (
      select 1 from public.conversations c
      where c.id = conversation_id and c.user_id = auth.uid()
    )
  );

drop policy if exists "images own rows" on public.generated_images;
create policy "images own rows" on public.generated_images
  for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "preferences own row" on public.user_preferences;
create policy "preferences own row" on public.user_preferences
  for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "usage own rows" on public.usage_records;
create policy "usage own rows" on public.usage_records
  for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

-- Optional persistent image bucket (private, owner-only paths: <user_id>/<file>).
insert into storage.buckets (id, name, public)
values ('generated-images', 'generated-images', false)
on conflict (id) do nothing;

drop policy if exists "images bucket owner read" on storage.objects;
create policy "images bucket owner read" on storage.objects
  for select using (
    bucket_id = 'generated-images' and (storage.foldername(name))[1] = auth.uid()::text
  );

drop policy if exists "images bucket owner write" on storage.objects;
create policy "images bucket owner write" on storage.objects
  for insert with check (
    bucket_id = 'generated-images' and (storage.foldername(name))[1] = auth.uid()::text
  );
