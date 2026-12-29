# FinTerra news job

About once an hour this reads the GDELT Project's free world news files, keeps the
headlines about strikes, sanctions, export limits, disasters, outages, attacks,
accidents, policy changes and protests that touch the places, goods and companies
on FinTerra's map, and loads them into FinTerra's database. Rules only, no AI.

- Only headlines, links, website names, dates and tone are stored; never article text.
- News data: [The GDELT Project](https://www.gdeltproject.org/), credited next to every story on the site.
- The rules live in the private FinTerra repository (data/pipelines/events) and are
  copied here; change them there first, then copy them here.
- Secret needed: `SUPABASE_DB_URL` (Settings > Secrets and variables > Actions).
