# News events

Recent news about the countries, goods, companies and sites on our map: strikes,
sanctions, export or import limits, conflict, natural disasters, accidents,
shutdowns, policy changes and protests.

- **Source:** the GDELT Project's Global Knowledge Graph files
  (`http://data.gdeltproject.org/gdeltv2/*.gkg.csv.zip`, one every 15 minutes,
  English-language news). GDELT allows any use, including commercial, with a
  citation and a link to <https://www.gdeltproject.org/>; the site shows both
  wherever events appear.
- **What we keep:** each story's headline, link, website, date and GDELT's tone
  score. Never the story itself.
- **How a headline becomes an event:** word rules only, no AI (see the top of
  `events.py`). It must name a kind of event and something on our map
  (countries and their common names, the goods in `GOODS`, the companies in
  `companies.json`, chokepoints, and named mines, ports and oil and gas fields).
  The same story on several websites becomes one event with a count.
- **Where it goes on the map:** the most precise place the headline names (a
  site, then a chokepoint, then the middle of a country). Events about only a
  company or a good have no point on the map; we never guess.

## Files

| File | What it does |
| --- | --- |
| `fetch_gdelt.py` | reads the 15-minute files since the last run (at most 24 hours) |
| `events.py` | the word rules, the list of things on our map, and the SQL |
| `companies.json` | companies to look for, with the names news uses for them |
| `run.py` | `fetch` then `build`, as the GitHub job runs them |
| `test_events.py` | tests: `python -m unittest discover -s data/pipelines/events -p 'test_*.py'` |

## Running

The GitHub job `.github/workflows/fetch-events.yml` runs at 06:11 and 18:11 UTC,
adds new events to the database (`db/migrations/0023_news_events.sql`) and drops
events older than the window: 14 days and at most 2,000 events on the free
database, 90 days once the repository variable `DB_LIMIT_MB` is 1000 or more.
When the database has less than 3 MB free it only tidies up. It never commits
to the repository, so it never starts a Vercel build.

To add a company, add a line to `companies.json` (its Global Energy Monitor id
and the names headlines use). To catch a new kind of headline, change the word
lists in `events.py` and add a test.
