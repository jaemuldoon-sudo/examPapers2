-- ============================================================
-- aiMATHS: add per-student level (LCH / LCO / JCH / JCO)
-- Run this once in the Supabase SQL Editor..............
-- ============================================================

-- 1) The column (nullable, so existing users are fine until tagged)
alter table paid_users
  add column if not exists level text;

-- 2) Keep the data clean: only the four valid levels (or null)
do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'paid_users_level_check'
  ) then
    alter table paid_users
      add constraint paid_users_level_check
      check (level is null or level in ('LCH','LCO','JCH','JCO'));
  end if;
end $$;

-- 3) RPC the app calls on login to tag the student with this app's level.
--    SECURITY DEFINER so it runs with owner rights (bypasses RLS safely).
--    Only updates an existing paid user; never creates rows; validates input.
create or replace function set_user_level(user_email text, user_level text)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  if user_level not in ('LCH','LCO','JCH','JCO') then
    return;  -- ignore anything unexpected
  end if;
  update paid_users
     set level = user_level
   where lower(email) = lower(user_email);
end;
$$;

-- allow the app's anon role to call it (same pattern as record_login)
grant execute on function set_user_level(text, text) to anon, authenticated;