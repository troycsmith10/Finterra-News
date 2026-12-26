-- 0022: news events (strikes, sanctions, export bans, disasters, outages and more)
-- for the places, goods, companies and sites on our map. Safe to run more than once; adds only.
--
-- In plain English:
--   * Twice a day data/pipelines/events (GitHub job "Fetch news events") asks the GDELT
--     Project's free news files (one every 15 minutes) for headlines, keeps those that describe an event about
--     something on our map, and adds them here. GDELT allows commercial use with a credit
--     and a link (https://www.gdeltproject.org/); every event keeps its own source link.
--   * We keep the headline, the link, the website, the date and GDELT's tone score, never the story itself.
--   * Only a rolling window is kept (14 days on the free database, longer after upgrading),
--     so this stays small: about 1 to 3 MB.
--   * news_event        one row per story (the same story on several websites is one row;
--                       "sources" counts the websites, "also" lists up to 8 of the others)
--   * news_event_about  what each story is about: countries (ISO3 slug), companies
--                       (their page slug: 'org-<gem id>', 'co-cik-<sec number>', ...), goods ('copper')
--                       and sites ('chokepoint-suez-canal', 'mine-...'), with the words that named each
--   * news_meta         when the job last ran and what it kept
--   * events_for(slugs, since, types, limit)  events about any of the given slugs (newest first)
--   * events_map(since, types)                events with a point on the map
--
-- Mirrors packages/schema/src/types.ts ("News events" section). Change both together.

create table if not exists public.news_event (
  id              text primary key,                 -- first 16 hex characters of sha1(url)
  day             date not null,
  seen_at         timestamptz not null,             -- when GDELT first saw the story
  title           text not null,
  url             text not null,
  domain          text not null default '',
  source_country  text,                             -- where the website is based (not where the event is)
  event_type      text not null check (event_type in
                    ('strike', 'sanctions', 'trade_restriction', 'disaster', 'outage', 'conflict', 'accident', 'policy', 'protest',
                     'deal', 'results', 'project', 'legal', 'leadership')),  -- the last five: company news (0127)
  sources         integer not null default 1,
  also            jsonb not null default '[]'::jsonb,   -- [{domain, url}] the same story elsewhere
  tone            real,                             -- GDELT's average tone of the wording: below 0 negative, above 0 positive (mostly -10 to +10)
  lon             double precision,                 -- the most precise place the headline names; null = no place named
  lat             double precision,
  place_slug      text,
  place_name      text
);
create index if not exists news_event_day_idx on public.news_event (day desc);
alter table public.news_event add column if not exists tone real;

create table if not exists public.news_event_about (
  event_id  text not null references public.news_event (id) on delete cascade,
  slug      text not null,
  kind      text not null check (kind in ('country', 'company', 'good', 'site')),
  name      text not null,
  pos       smallint not null default 0,              -- 0 = named first in the headline
  primary key (event_id, slug)
);
alter table public.news_event_about add column if not exists pos smallint not null default 0;
-- The headline's own words that named it ("Zijin" for Zijin Mining Group), so every tag can be checked (26 Dec 2026).
alter table public.news_event_about add column if not exists matched text;
create index if not exists news_event_about_slug_idx on public.news_event_about (slug);

create table if not exists public.news_meta (
  id              smallint primary key check (id = 1),
  updated_at      timestamptz not null,
  last_query_end  timestamptz not null,
  window_days     integer not null,
  source_name     text not null,
  source_url      text not null,
  last_run        jsonb not null default '{}'::jsonb
);

do $$
declare
  t text;
begin
  foreach t in array array['news_event', 'news_event_about', 'news_meta'] loop
    execute format('alter table public.%I enable row level security', t);
    if not exists (select 1 from pg_policies where schemaname = 'public' and tablename = t and policyname = 'Public read') then
      execute format('create policy "Public read" on public.%I for select to anon, authenticated using (true)', t);
    end if;
    execute format('grant select on public.%I to anon, authenticated', t);
  end loop;
end $$;

-- Plain names for the kinds of event (also used by the Tables view).
create or replace function public.news_event_label(p_type text)
returns text
language sql immutable
set search_path = public
as $$
  select case p_type
    when 'strike' then 'Strike'
    when 'sanctions' then 'Sanctions'
    when 'trade_restriction' then 'Export or import limits'
    when 'disaster' then 'Natural disaster'
    when 'outage' then 'Shutdown, outage or supply cut'
    when 'conflict' then 'Conflict or attack'
    when 'accident' then 'Accident'
    when 'policy' then 'Policy change'
    when 'protest' then 'Protest'
    when 'deal' then 'Deals and stakes'
    when 'results' then 'Results and output'
    when 'project' then 'New projects'
    when 'legal' then 'Courts and regulators'
    when 'leadership' then 'Leadership changes'
    else p_type end;
$$;

create or replace function public.news_event_json(e public.news_event)
returns jsonb
language sql stable
set search_path = public
as $$
  select jsonb_build_object(
    'id', e.id, 'day', e.day, 'seenAt', e.seen_at, 'title', e.title, 'url', e.url, 'domain', e.domain,
    'sourceCountry', e.source_country, 'type', e.event_type, 'typeLabel', news_event_label(e.event_type),
    'sources', e.sources, 'also', e.also, 'tone', e.tone, 'lon', e.lon, 'lat', e.lat,
    'place', case when e.place_slug is null then null else jsonb_build_object('slug', e.place_slug, 'name', e.place_name) end,
    'about', coalesce((select jsonb_agg(jsonb_strip_nulls(jsonb_build_object('slug', a.slug, 'name', a.name, 'kind', a.kind, 'matched', a.matched)) order by a.pos)
                       from news_event_about a where a.event_id = e.id), '[]'::jsonb));
$$;

-- Events about any of the given slugs (all events when p_slugs is null), newest first.
create or replace function public.events_for(p_slugs text[] default null, p_since date default null,
                                             p_types text[] default null, p_limit integer default 50)
returns jsonb
language sql stable
set search_path = public
as $$
  with picked as (
    select e.* from news_event e
    where e.day >= coalesce(p_since, current_date - 30)
      and (p_types is null or e.event_type = any (p_types))
      and (p_slugs is null or exists (select 1 from news_event_about a where a.event_id = e.id and a.slug = any (p_slugs)))
    order by e.seen_at desc
    limit least(greatest(coalesce(p_limit, 50), 1), 500))
  select jsonb_build_object(
    'updatedAt', (select updated_at from news_meta where id = 1),
    'windowDays', (select window_days from news_meta where id = 1),
    'source', jsonb_build_object('name', coalesce((select source_name from news_meta where id = 1), 'The GDELT Project'),
                                 'url', coalesce((select source_url from news_meta where id = 1), 'https://www.gdeltproject.org/')),
    'events', coalesce((select jsonb_agg(news_event_json(p) order by p.seen_at desc) from picked p), '[]'::jsonb));
$$;

-- Events with a point on the map, for the map's Events layer (small: no 'about' list).
create or replace function public.events_map(p_since date default null, p_types text[] default null)
returns jsonb
language sql stable
set search_path = public
as $$
  select jsonb_build_object(
    'updatedAt', (select updated_at from news_meta where id = 1),
    'events', coalesce(jsonb_agg(jsonb_build_object(
        'id', e.id, 'day', e.day, 'title', e.title, 'url', e.url, 'domain', e.domain, 'type', e.event_type,
        'sources', e.sources, 'lon', e.lon, 'lat', e.lat, 'placeSlug', e.place_slug, 'placeName', e.place_name)
      order by e.seen_at desc), '[]'::jsonb))
  from (select * from news_event
        where lon is not null
          and day >= coalesce(p_since, current_date - 14)
          and (p_types is null or event_type = any (p_types))
        order by seen_at desc limit 2000) e;
$$;

-- One row per event, for Tables and Visualise. Country, good and company are the first
-- of each that the headline names; the "... named" columns list all of them.
create or replace view public.tbl_news_events with (security_invoker = true) as
select e.id, e.seen_at, e.day, date_trunc('month', e.day)::date as month, extract(year from e.day)::int as year,
       e.event_type, news_event_label(e.event_type) as event_label, e.title, e.domain, e.url, e.sources, e.tone,
       e.place_name, e.place_slug, e.lon, e.lat,
       c.slug as country, c.name as country_name,
       g.slug as good, g.name as good_name,
       o.slug as company, o.name as company_name,
       (select string_agg(a.name, ', ' order by a.pos) from news_event_about a where a.event_id = e.id) as about_names
from news_event e
left join lateral (select slug, name from news_event_about a where a.event_id = e.id and a.kind = 'country' order by a.pos limit 1) c on true
left join lateral (select slug, name from news_event_about a where a.event_id = e.id and a.kind = 'good' order by a.pos limit 1) g on true
left join lateral (select slug, name from news_event_about a where a.event_id = e.id and a.kind = 'company' order by a.pos limit 1) o on true;
grant select on public.tbl_news_events to anon, authenticated;

grant execute on function public.news_event_label(text) to anon, authenticated;
grant execute on function public.news_event_json(public.news_event) to anon, authenticated;
grant execute on function public.events_for(text[], date, text[], integer) to anon, authenticated;
grant execute on function public.events_map(date, text[]) to anon, authenticated;
