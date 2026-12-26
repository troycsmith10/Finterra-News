-- Everything in our database that a news headline can be tagged to, beyond the
-- countries, goods and sites in the site's search list (apps/web/public/search/core.json):
--   companies: every company that is listed (a ticker, ISIN or SEC number) or owns
--              or runs at least one site on our map;
--   places:    every place name, so a one-word company called after a place is never used;
--   sites:     named mines, fields, ports, terminals, refineries, steel, chemical
--              and big power plants (not wind or solar farms: they are named after
--              villages, which headlines use for other things).
-- Read-only. The news job (run.py subjects) wraps it in COPY (...) TO STDOUT WITH CSV HEADER
-- and saves the answer as subjects.csv, so this file is ONE select with no semicolon.
select kind, slug, name, facility_type, lon, lat, listed, owns
from (
  select 'company'::text as kind, e.slug, e.name, null::text as facility_type,
         null::double precision as lon, null::double precision as lat,
         exists (select 1 from entity_code c where c.entity_id = e.id and c.scheme in ('ticker', 'isin', 'sec_cik')) as listed,
         (select count(*) from link l where l.from_id = e.id and l.kind in ('owns', 'operates'))::int as owns
  from entity e
  where e.kind = 'org'
  union all
  select 'site', e.slug, e.name, f.facility_type,
         round(st_x(e.point::geometry)::numeric, 4)::double precision, round(st_y(e.point::geometry)::numeric, 4)::double precision,
         false, 0
  from entity e
  join facility f on f.entity_id = e.id
  where e.kind = 'facility'
    and f.facility_type in ('mine', 'oil_gas_field', 'port', 'lng_terminal', 'coal_terminal', 'refinery', 'steel_plant', 'chemical_plant', 'chip_fab', 'power_plant')
    and not (f.facility_type = 'power_plant' and e.name ~* '\m(wind|solar|photovoltaic|pv|biomass|biogas)\M')
  union all
  -- Place names (countries, states, provinces, cities): never used as a one-word company name.
  select 'place', e.slug, e.name, null, null, null, false, 0
  from entity e where e.kind = 'place'
) s
where kind in ('site', 'place') or listed or owns > 0
order by kind, slug
