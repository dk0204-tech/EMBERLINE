-- RUN ONLY AFTER the staged backfill is verified.
-- 1. Apply 0002 and 0003.
-- 2. Run: python scripts/backfill_images.py --dry-run
-- 3. Run: python scripts/backfill_images.py
-- 4. Run: python scripts/backfill_images.py --verify
-- 5. Take a database backup.
-- 6. Apply this file manually. It is not part of the automatic migration chain.

begin;

do $$
begin
  if exists (
    select 1 from public.image_backfill
    where status not in ('verified', 'skipped')
  ) then
    raise exception 'image backfill is incomplete; refusing to drop image_base64';
  end if;
end $$;

alter table public.generated_images drop column if exists image_base64;

commit;
