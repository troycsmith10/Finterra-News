-- A database login for the news job alone, instead of the owner's (security review 29 Dec 2026, H3).
-- It can read what any visitor to the site can read, and add, change and remove rows in the three news tables.
-- It cannot touch any other table, or change the shape of anything. Safe to run more than once. Adds only.
-- It cannot log in until mac/news_login.py gives it a password.
set local lock_timeout = '5s';
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'news_job') then
    create role news_job nologin noinherit connection limit 6;
  end if;
end $$;
alter role news_job inherit;
grant anon to news_job;   -- reads only: the same as the site's public key
alter role news_job set search_path = public, extensions;
grant usage on schema public, extensions to news_job;
grant select, insert, update, delete on public.news_event, public.news_event_about, public.news_meta to news_job;
do $$ declare t text; begin
  foreach t in array array['news_event', 'news_event_about', 'news_meta'] loop
    if not exists (select 1 from pg_policies where schemaname = 'public' and tablename = t and policyname = 'News job') then
      execute format('create policy "News job" on public.%I for all to news_job using (true) with check (true)', t);
    end if;
  end loop;
end $$;
