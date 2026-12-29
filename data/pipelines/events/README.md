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
- **Tagged by slug to our own database (26 Dec 2026):** besides the search list and
  `companies.json`, the job reads every listed or site-owning company and every named site
  from the database (`subjects.sql` -> `subjects.csv`) and tags each story to their page slug.
  `subjects.py` holds the rules (everyday-word names need their capitals and a listing,
  shared names are skipped, sites need their word, e.g. "mine"). Each tag keeps the headline's
  words that made it (`news_event_about.matched`), and the run log lists every company and
  site tag so a wrong one is easy to spot. Everyday words: Webster's Second (1934, public
  domain), `common_words.txt.gz`.
- **Company news kinds:** deals and stakes, results and output, new projects, courts and
  regulators, and leadership changes, kept only when the headline names a company or site.
  Off until the repository variable `NEWS_COMPANY_KINDS` is `on` (switch it on with the
  website release that shows them).
- **Chinese-language stories (China data gaps, 28 Dec 2026):** GDELT's translated files
  (`*.translation.gkg.csv.zip`), Chinese only. GDELT publishes no translated headline, so the
  kind comes from the themes it found in its English translation (sanctions, conflict,
  disasters, accidents, strikes, protests only) and the names from its organisations; a story
  must name a company, site or good on our map, and the headline shows in Chinese with
  "(Chinese-language report)". The trusted-outlet rule still applies, so Chinese outlets only
  count once Troy adds them to `trustedSources.json`. Repository variable `NEWS_TRANSLINGUAL`:
  `survey` (default) reads them and reports outlets, organisations, themes and examples in the
  run summary without loading any; `on` loads them; `off` skips the files.
- **A page's own news:** `events_for_subject(kind, slug, ...)` (db/migrations/0127) gives a
  company's news together with the companies it owns (half or more) and its sites (a quarter
  or more), each story saying which it names. Facts only: headlines as written, no tone or
  rating next to a company.
- **Where it goes on the map:** the most precise place the headline names (a
  site, then a chokepoint, then the middle of a country). Events about only a
  company or a good have no point on the map; we never guess.

## Files

| File | What it does |
| --- | --- |
| `fetch_gdelt.py` | reads the 15-minute files since the last run (at most 24 hours) |
| `events.py` | the word rules, the list of things on our map, and the SQL |
| `companies.json` | companies checked by hand, with the names news uses for them (they win any shared name) |
| `subjects.sql` / `subjects.py` | every listed or site-owning company and named site in the database, and the rules for their names |
| `common_words.txt.gz` | everyday English words (Webster's Second, public domain), so "Shell" or "Mint" alone never tags a company |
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

## The big story rule (29 Dec 2026)

On 28 and 29 December trusted outlets ran 734 headlines on the US strikes on Cuba and the job kept 8, because most
named no good, port or company. Now a conflict, disaster, outage, protest or strike in a country is also kept when at
least 3 trusted outlets report it within 3 hours: the most widely run headlines, at most 2 a country every 3 hours and
10 a day (`big_stories` in `events.py`). Comment, questions and crime are left out. The workflow saves the last two
days' headlines (`recent.csv`) so hourly runs share those limits.

Words for each country (Cuban, Havana, Beirut) are in `apps/web/src/lib/countryWords.json`, shared with the News
page's search. To read a past day again, run the workflow with `since` and `until` (at most 24 hours).
