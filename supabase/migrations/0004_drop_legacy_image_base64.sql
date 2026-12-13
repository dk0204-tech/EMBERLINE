-- RUN ONLY AFTER the staged backfill is verified.
-- 1. Apply 0002 and 0003.
-- 2. Run: python scripts/backfill_images.py --dry-run
-- 3. Run: python scripts/backfill_images.py --apply
-- 4. Run: python scripts/backfill_images.py --verify
-- 5. Take a database backup.
-- 6. Apply this file manually. It is not part of the automatic migration chain.
--
-- The guard below FAILS CLOSED. It refuses to drop the legacy column unless
-- every generated_images row that still carries image_base64 is tracked by a
-- fully verified image_backfill row whose storage_path, SHA-256 and byte size
-- exist and agree with the generated_images storage metadata. An empty
-- tracking table, untracked rows, 'skipped' rows and rows with missing or
-- disagreeing metadata all block the drop. SQL cannot re-download the stored
-- objects, so step 4 (scripts/backfill_images.py --verify) must be run first:
-- it re-downloads every object from the recorded storage_path and compares
-- both SHA-256 and byte size.

begin;

do $$
declare
  legacy_images integer;
  unsafe_images integer;
begin
  -- 1. No pending, copied or failed tracking rows may remain: the backfill
  --    run itself must have finished cleanly.
  if exists (
    select 1 from public.image_backfill
    where status not in ('verified', 'skipped')
  ) then
    raise exception 'image backfill is incomplete; refusing to drop image_base64';
  end if;

  -- 2. Every remaining legacy image must be tracked, verified and in agreement.
  --    This is what makes an empty image_backfill table fail while legacy
  --    image data still exists, and stops 'skipped' rows from bypassing
  --    verification.
  select count(*) into legacy_images
    from public.generated_images
    where image_base64 is not null;

  if legacy_images > 0 then
    select count(*) into unsafe_images
      from public.generated_images g
      left join public.image_backfill b on b.image_id = g.id
      where g.image_base64 is not null
        and (
          b.image_id is null                                   -- untracked (incl. empty table)
          or b.status <> 'verified'                            -- 'skipped' may not bypass
          or b.storage_path is null or b.storage_path = ''
          or b.sha256 is null or b.sha256 !~ '^[0-9a-f]{64}$'
          or b.bytes is null or b.bytes <= 0
          or g.storage_path is distinct from b.storage_path    -- database metadata
          or g.storage_sha256 is distinct from b.sha256        -- must agree with the
          or g.storage_bytes is distinct from b.bytes          -- backfill record
        );
    if unsafe_images > 0 then
      raise exception
        'image backfill verification failed: % of % legacy image(s) are not fully verified with agreeing metadata; refusing to drop image_base64',
        unsafe_images, legacy_images;
    end if;
  end if;
end $$;

alter table public.generated_images drop column if exists image_base64;

commit;
