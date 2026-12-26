-- 0127: news tagged to every company and site in our database, and each page's own news (26 Dec 2026).
-- Safe to run more than once. Adds only: no data is changed or removed.
--
-- In plain English:
--   * The news job (data/pipelines/events) now tags each story to the companies and sites in our
--     database by their page slug (subjects.sql), not only to a hand-made list of 79 companies,
--     and keeps five kinds of company news: deals and stakes, results and output, new projects,
--     courts and regulators, and leadership changes. This file lets the table hold those kinds.
--   * news_subject_slugs(kind, slug): what a page's news covers. A company covers itself, the
--     companies it owns (half or more, up to two steps down) and the sites it or they own or run
--     (a quarter or more); a country, good or site covers itself.
--   * events_for_subject(kind, slug, since, types, limit): that news, newest first, each story with
--     "via": which of those it names (the company itself, a subsidiary or one of its sites).
--   Facts only: headlines as their publishers wrote them, never a rating or a view on a share.
--
-- Mirrors packages/schema/src/types.ts ("News events" section). Change both together.

-- The five company kinds. The check is replaced by a wider one (a check, not data: nothing is removed).
do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'public.news_event'::regclass and conname = 'news_event_event_type_check'
      and pg_get_constraintdef(oid) like '%leadership%') then
    alter table public.news_event drop constraint if exists news_event_event_type_check;
    alter table public.news_event add constraint news_event_event_type_check check (event_type in
      ('strike', 'sanctions', 'trade_restriction', 'disaster', 'outage', 'conflict', 'accident', 'policy', 'protest',
       'deal', 'results', 'project', 'legal', 'leadership'));
  end if;
end $$;

-- What a page's news covers. rel: 'self', 'subsidiary' or 'site'. At most 400 slugs (the biggest owners
-- have thousands of power plants; their own name and their biggest holdings come first).
create or replace function public.news_subject_slugs(p_kind text, p_slug text)
returns table (slug text, kind text, name text, rel text)
language sql stable
set search_path = public
as $$
  with recursive me as (
    select e.id, e.slug, e.name, e.kind as ekind from entity e
    where e.slug = p_slug
      and e.kind = case p_kind when 'company' then 'org' when 'country' then 'place' when 'good' then 'thing' when 'site' then 'facility' else '-' end
    limit 1
  ),
  subs (id, depth) as (
    select l.to_id, 1 from me join link l on l.from_id = me.id
    join entity t on t.id = l.to_id and t.kind = 'org'
    where p_kind = 'company' and l.kind = 'owns' and (l.share_pct is null or l.share_pct >= 50) and (l.valid_to is null or l.valid_to > current_date)
    union
    select l.to_id, s.depth + 1 from subs s join link l on l.from_id = s.id
    join entity t on t.id = l.to_id and t.kind = 'org'
    where s.depth < 2 and l.kind = 'owns' and (l.share_pct is null or l.share_pct >= 50) and (l.valid_to is null or l.valid_to > current_date)
  ),
  owners as (
    select me.id, 0 as depth from me where p_kind = 'company'
    union
    select id, min(depth) from subs group by id
  ),
  sites as (
    select f.id, max(coalesce(l.share_pct, 100)) as share, min(o.depth) as depth
    from owners o join link l on l.from_id = o.id and l.kind in ('owns', 'operates')
    join entity f on f.id = l.to_id and f.kind = 'facility'
    where (l.share_pct is null or l.share_pct >= 25) and (l.valid_to is null or l.valid_to > current_date)
    group by f.id
  ),
  everything as (
    select me.slug, case me.ekind when 'org' then 'company' when 'place' then 'country' when 'thing' then 'good' else 'site' end as kind,
           me.name, 'self' as rel, 0 as ord, 0::numeric as w from me
    union all
    select e.slug, 'company', e.name, 'subsidiary', 1, s.depth from subs s join entity e on e.id = s.id
    union all
    select e.slug, 'site', e.name, 'site', 2, s.depth * 1000 - s.share from sites s join entity e on e.id = s.id
  )
  select distinct on (ord, slug) slug, kind, name, rel from (
    select * from everything order by ord, w, slug limit 400
  ) x order by ord, slug;
$$;

create or replace function public.events_for_subject(p_kind text, p_slug text, p_since date default null,
                                                     p_types text[] default null, p_limit integer default 50)
returns jsonb
language sql stable
set search_path = public
as $$
  with s as (select * from news_subject_slugs(p_kind, p_slug)),
  picked as (
    select e.id, e.seen_at,
           (select jsonb_agg(jsonb_build_object('slug', s.slug, 'name', s.name, 'kind', s.kind, 'rel', s.rel)
                             order by case s.rel when 'self' then 0 when 'subsidiary' then 1 else 2 end, a.pos)
            from news_event_about a join s on s.slug = a.slug where a.event_id = e.id) as via
    from news_event e
    where e.day >= coalesce(p_since, current_date - 30)
      and (p_types is null or e.event_type = any (p_types))
      and exists (select 1 from news_event_about a join s on s.slug = a.slug where a.event_id = e.id)
    order by e.seen_at desc
    limit least(greatest(coalesce(p_limit, 50), 1), 500))
  select jsonb_build_object(
    'updatedAt', (select updated_at from news_meta where id = 1),
    'windowDays', (select window_days from news_meta where id = 1),
    'source', jsonb_build_object('name', coalesce((select source_name from news_meta where id = 1), 'The GDELT Project'),
                                 'url', coalesce((select source_url from news_meta where id = 1), 'https://www.gdeltproject.org/')),
    'subject', jsonb_build_object('kind', p_kind, 'slug', p_slug,
                                  'subsidiaries', (select count(*) from s where rel = 'subsidiary'),
                                  'sites', (select count(*) from s where rel = 'site')),
    'events', coalesce((select jsonb_agg(news_event_json(e) || jsonb_build_object('via', p.via) order by p.seen_at desc)
                        from picked p join news_event e on e.id = p.id), '[]'::jsonb));
$$;

grant execute on function public.news_subject_slugs(text, text) to anon, authenticated;
grant execute on function public.events_for_subject(text, text, date, text[], integer) to anon, authenticated;
