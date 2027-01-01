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

## On the Mac (from 1 January 2027)

`mac/refresh_news.py` does the same work every 30 minutes on Troy's Mac, started by macOS at 5 and 35 minutes
past the hour, without GitHub and without a runner lane. After the Mac sleeps it catches up by itself.

- Switch on, or apply a change to the timer: `bash mac/install.sh`
- Switch off: `bash mac/install.sh remove`
- Log: `~/finterra-work/news-job/news.log`

## The news job on Vercel

`api/refresh.py` does the same work on Vercel at 20 and 50 minutes past each hour (`vercel.json`), so the news
refreshes when the Mac is off. It is its own small Vercel project, apart from the website. Settings are in that
project (Production): `DATABASE_URL`, `CRON_SECRET`, and `NEWS_MODE=live` (anything else = practice, loads nothing).
The Mac and Vercel can both be on: each reads only what the other has not, and nothing is added twice.
Turn it off: Vercel, this project, Schedules, Cron Jobs, Disable Cron Jobs.
