-- One fact from FinTerra's own data for each news story (the News page).
--
-- news_facts(slugs) returns, for each country or site a story names:
--   countries (ISO3): the economy's size and growth (World Bank), and the goods
--     where the country ranks in the world's top 20 producers or exporters
--     (US EIA for oil, USDA for crops), latest full year only, with its rank;
--   sites (chokepoints, ports and so on): the site's own one-line description.
-- Only real figures with their source and year; nothing is estimated here.
-- Read-only, safe to run again.

create or replace function public.news_facts(p_slugs text[])
returns jsonb
language sql stable
set search_path = public
as $$
  with want as (select distinct unnest(p_slugs) as slug),
  goods_raw as (
    select c.slug as iso3, t.slug as good, f.source_id as src, f.measure as m,
           extract(year from f.period_start)::int as y, f.value as v
    from fact f
    join entity t on t.id = f.entity_id
    join place p on p.entity_id = f.place_id
    join entity c on c.id = p.entity_id
    where f.source_id in ('usda-psd', 'eia-intl')
      and f.measure in ('production', 'exports')
      and f.period_start < date_trunc('year', now())::date
      and f.value > 0
      and c.slug ~ '^[A-Z]{3}$'
      and t.slug in ('oil', 'wheat', 'corn', 'soybeans', 'rice', 'coffee', 'cotton', 'sugar', 'palm-oil', 'barley', 'cocoa')
      -- EIA's oil exports stop years earlier than its production figures; production only.
      and not (f.source_id = 'eia-intl' and f.measure = 'exports')
  ),
  latest as (select good, m, max(y) as y from goods_raw group by good, m),
  ranked as (
    select g.*, rank() over (partition by g.good, g.m order by g.v desc) as rk
    from goods_raw g join latest l using (good, m, y)
  ),
  goods as (
    select iso3, jsonb_object_agg(good || ':' || m, jsonb_build_array(round(v::numeric), y, rk, src)) as j
    from ranked where rk <= 20 and iso3 in (select slug from want)
    group by iso3
  ),
  wb as (
    select e.slug as iso3, e.name, f.measure, f.value, extract(year from f.period_start)::int as y,
           row_number() over (partition by e.slug, f.measure order by f.period_start desc) as rn
    from fact f join entity e on e.id = f.entity_id
    where f.source_id = 'worldbank-wdi' and f.measure in ('gdp_usd', 'gdp_growth_pct')
      and f.value is not null and e.slug in (select slug from want)
  ),
  econ as (
    select iso3, min(name) as name,
           max(case when measure = 'gdp_usd' then jsonb_build_array(round(value::numeric), y)::text end)::jsonb as gdp,
           max(case when measure = 'gdp_growth_pct' then jsonb_build_array(round(value::numeric, 1), y)::text end)::jsonb as growth
    from wb where rn = 1 group by iso3
  ),
  countries as (
    select coalesce(econ.iso3, goods.iso3) as slug,
           jsonb_strip_nulls(jsonb_build_object(
             'kind', 'country',
             'name', coalesce(econ.name, (select name from entity where slug = coalesce(econ.iso3, goods.iso3) and kind = 'place' limit 1)),
             'gdp', econ.gdp, 'growth', econ.growth, 'goods', goods.j)) as j
    from econ full join goods using (iso3)
  ),
  sites as (
    select e.slug, jsonb_build_object('kind', 'site', 'name', e.name, 'text', e.description, 'source', s.name) as j
    from entity e left join source s on s.id = e.source_id
    where e.slug in (select slug from want) and e.slug !~ '^[A-Z]{3}$' and nullif(e.description, '') is not null
  )
  select coalesce(jsonb_object_agg(slug, j), '{}'::jsonb)
  from (select slug, j from countries union all select slug, j from sites) x;
$$;

grant execute on function public.news_facts(text[]) to anon, authenticated;
