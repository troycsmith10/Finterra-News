#!/usr/bin/env python3
"""
The news job on Troy's Mac: every 30 minutes, started by macOS itself (launchd), not by GitHub.

It does what .github/workflows/fetch-events.yml does (read GDELT's 15-minute files since the last
read, keep the events about things on our map, add them to the database) without GitHub and without
using a runner lane, so it never waits behind a long data load.

- After sleep: launchd starts one run as soon as the Mac wakes. The run waits for the internet, then reads
  everything since the last read, in steps of at most 23 hours (fetch_gdelt.py reads at most 24 at a time).
- One at a time: a second start stops at once.
- New rules: it takes the newest code from this repository's main branch, and keeps the previous
  code if the new code's tests fail.
- It gives way to data loads: it waits at most 5 seconds for a busy table, then leaves it to the next run.
- It never changes table or function definitions, only news_event, news_event_about and news_meta rows.

Settings: ~/.finterra/news.env, one line DATABASE_URL=... , readable by this Mac user only.
By hand:  python3 mac/refresh_news.py            run now
          python3 mac/refresh_news.py --dry-run  read and sort the news, load nothing
Log:      ~/finterra-work/news-job/news.log
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVENTS = REPO / "data" / "pipelines" / "events"
HOME = Path(os.environ.get("NEWS_JOB_HOME") or Path.home() / "finterra-work" / "news-job")
SETTINGS = Path(os.environ.get("NEWS_JOB_SETTINGS") or Path.home() / ".finterra" / "news.env")
WINDOW_DAYS, MAX_ROWS = 90, 40000      # as in fetch-events.yml on Supabase Pro
STEP = timedelta(hours=23)             # under fetch_gdelt.MAX_SPAN, so no hour is skipped after a long sleep
MAX_STEPS = 14                         # at most about two weeks in one run
SUBJECTS_MAX_AGE = 6 * 3600            # the list of companies and sites changes rarely: read it 4 times a day
LOOK_BACK = timedelta(hours=3)         # events.BIG_HOURS: each run sorts the last 3 hours again (kept on this Mac, not read twice)
WARN_AFTER = 6                         # failed runs in a row (3 hours) before a notice on the screen


def say(text: str) -> None:
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z  {text}", flush=True)


def read_settings(path: Path) -> dict[str, str]:
    if not path.exists():
        sys.exit(f"{path} is missing: the news job needs DATABASE_URL there")
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        sys.exit(f"{path} can be read by others: run chmod 600 on it")
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("'\"")
    if not out.get("DATABASE_URL"):
        sys.exit(f"{path} has no DATABASE_URL")
    return out


def steps(since: datetime | None, end: datetime) -> list[tuple[datetime | None, datetime]]:
    """The stretches to read, oldest first, none longer than STEP."""
    if since is None:
        return [(None, end)]
    out = []
    while end - since > STEP and len(out) < MAX_STEPS - 1:
        out.append((since, since + STEP))
        since += STEP
    out.append((since, min(end, since + STEP)))
    return out


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def wait_for_internet(seconds: int = 300) -> bool:
    """Wi-Fi takes a moment after the Mac wakes."""
    until = time.monotonic() + seconds
    while True:
        try:
            socket.create_connection(("data.gdeltproject.org", 80), timeout=10).close()
            return True
        except OSError:
            if time.monotonic() > until:
                return False
            time.sleep(10)


class Job:
    def __init__(self, url: str, work: Path, dry_run: bool):
        self.work, self.dry_run = work, dry_run
        # libpq reads the address from the environment, so the password never shows in the list of running programs.
        self.env = {**os.environ, "PATH": "/opt/homebrew/opt/libpq/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                    "PGCONNECT_TIMEOUT": "20", "PYTHONDONTWRITEBYTECODE": "1",
                    # No Chinese-language files (they double the download). Company news (deals, results, projects, courts, leadership) is on.
                    "NEWS_TRANSLINGUAL": "off", "NEWS_COMPANY_KINDS": "on"}
        # GDELT sends callers on to https. Python from python.org has no list of trusted certificates: use macOS's own.
        if os.path.exists("/etc/ssl/cert.pem"):
            self.env.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")
        self.env.pop("DATABASE_URL", None)
        self.env.update(pg_env(url))

    def psql(self, *args: str, **kw) -> str:
        # Every question, reads included, gives up after 5 seconds behind a busy table and after 60 seconds in all.
        return subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction",
                               "-c", "set local lock_timeout = '5s'", "-c", "set local statement_timeout = '60s'", *args], env=self.env, check=True, timeout=180,
                              stdout=kw.pop("stdout", subprocess.PIPE), text=True, **kw).stdout

    def last_read(self) -> datetime | None:
        s = self.psql("-At", "-c", "select to_char(last_query_end at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS') from public.news_meta where id = 1").strip()
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc) if s else None

    def save_csv(self, query: str, name: str) -> None:
        part = self.work / (name + ".part")
        with part.open("w", encoding="utf-8") as f:
            self.psql("-c", f"copy ({query}) to stdout with csv header", stdout=f)
        part.replace(self.work / name)

    def python(self, *args: str) -> None:
        # Six hours of sleep mid-run is fine: these limits count waking time only.
        subprocess.run([sys.executable, "-u", str(EVENTS / "run.py"), *args], env={k: v for k, v in self.env.items() if not k.startswith("PG")},
                       check=True, timeout=1200)

    def look_back(self, until: datetime) -> None:
        """Adds the stories read in the last 3 hours to this run's, so a big story is seen even when its outlets
        publish in different half hours."""
        new, kept = self.work / "articles.json", self.work / "last_hours.json"
        rows = {a["url"]: a for a in json.loads(new.read_text(encoding="utf-8"))}
        if kept.exists():
            try:
                rows = {**{a["url"]: a for a in json.loads(kept.read_text(encoding="utf-8"))}, **rows}
            except ValueError:
                pass   # half-written when the Mac went off: start again from this run
        first = (until - LOOK_BACK).strftime("%Y%m%dT%H%M%SZ")
        kept.write_text(json.dumps([a for a in rows.values() if a["seendate"] >= first]), encoding="utf-8")
        new.write_text(json.dumps(list(rows.values())), encoding="utf-8")

    def read(self, since: datetime | None, until: datetime) -> None:
        for old in ("articles.json", "searches.json", "recent.csv", "known.csv", "load.sql", "summary.json"):
            (self.work / old).unlink(missing_ok=True)
        self.python("fetch", str(self.work), "--until", iso(until), *(["--since", iso(since)] if since else []))
        self.look_back(until)
        subjects = self.work / "subjects.csv"
        if not subjects.exists() or time.time() - subjects.stat().st_mtime > SUBJECTS_MAX_AGE:
            sql = "\n".join(x for x in (EVENTS / "subjects.sql").read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--"))
            self.save_csv(sql, "subjects.csv")
        self.save_csv(RECENT, "recent.csv")
        self.save_csv(KNOWN, "known.csv")
        self.python("build", str(self.work), "--window-days", str(WINDOW_DAYS), "--max-rows", str(MAX_ROWS))
        if self.dry_run:
            say("Practice run: nothing loaded")
            return
        self.load()

    def load(self) -> None:
        self.psql("-f", str(self.work / "load.sql"))


# The stories already held, so the 3 hours each run sorts again add nothing twice.
KNOWN = """select e.id, to_char(e.seen_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as seen_at, e.event_type as type, a.slug, e.title
  from public.news_event e join public.news_event_about a on a.event_id = e.id where e.day >= current_date - 2 order by e.seen_at"""
# As in fetch-events.yml step 3b: the big story rule shares one daily limit per country between runs.
RECENT = """select to_char(e.seen_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as seen_at, e.event_type as type, a.slug, e.title
  from public.news_event e join public.news_event_about a on a.event_id = e.id
  where e.day >= current_date - 2
    and not exists (select 1 from public.news_event_about x where x.event_id = e.id and x.kind <> 'country')"""


def pg_env(url: str) -> dict[str, str]:
    from urllib.parse import parse_qs, unquote, urlsplit
    u = urlsplit(url)
    out = {"PGHOST": u.hostname or "", "PGPORT": str(u.port or 5432), "PGUSER": unquote(u.username or ""),
           "PGPASSWORD": unquote(u.password or ""), "PGDATABASE": unquote(u.path.lstrip("/")) or "postgres"}
    out["PGSSLMODE"] = parse_qs(u.query).get("sslmode", ["require"])[0]
    return out


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, timeout=120, capture_output=True, text=True,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}).stdout.strip()


def take_new_code() -> None:
    """Moves to the newest main if its tests pass. Any trouble: carry on with the code we have."""
    try:
        git("fetch", "-q", "origin", "main")
        old, new = git("rev-parse", "HEAD"), git("rev-parse", "origin/main")
        refused = HOME / "refused"
        if "mac/refresh_news.py" not in git("ls-tree", "--name-only", new, "mac/"):
            return   # main does not have the Mac job yet
        if old == new or (refused.exists() and refused.read_text().strip() == new):
            return
        git("checkout", "-q", "--force", "--detach", new)
        t = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(EVENTS), "-p", "test_*.py"], timeout=600, capture_output=True,
                           text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        if t.returncode:
            git("checkout", "-q", "--force", "--detach", old)
            refused.write_text(new)
            say(f"New code {new[:8]} failed its tests: staying on {old[:8]}\n{t.stderr[-800:]}")
            return
        say(f"Updated the news rules from {old[:8]} to {new[:8]}")
        os.execv(sys.executable, [sys.executable, *sys.argv])   # start again with the new copy of this file
    except (subprocess.SubprocessError, OSError) as e:
        say(f"Could not look for new code ({type(e).__name__}): using the code already here")


def count_failure(failed: bool) -> None:
    f = HOME / "failures"
    n = (int(f.read_text() or 0) if f.exists() else 0) + 1 if failed else 0
    f.write_text(str(n))
    if n and n % WARN_AFTER == 0 and shutil.which("osascript"):
        subprocess.run(["osascript", "-e", f'display notification "The last {n} tries failed. See finterra-work/news-job/news.log" with title "Cartonyx news is not refreshing"'], check=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="load nothing")
    ap.add_argument("--no-update", action="store_true", help="do not look for newer code")
    a = ap.parse_args()
    HOME.mkdir(parents=True, exist_ok=True)
    log = HOME / "news.log"
    if log.exists() and log.stat().st_size > 2_000_000:   # launchd holds the file open, so copy and empty it
        shutil.copyfile(log, HOME / "news.old.log")
        os.truncate(log, 0)
    lock = (HOME / "lock").open("w")     # closed on exec, so the restart in take_new_code takes it again
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        say("Another run is still going: nothing to do")
        return 0
    settings = read_settings(SETTINGS)
    if not wait_for_internet():
        say("No internet: the next run reads what this one missed")
        return 0
    if not a.no_update:
        take_new_code()
    work = HOME / "work"
    work.mkdir(exist_ok=True)
    job = Job(settings["DATABASE_URL"], work, a.dry_run)
    try:
        # GDELT publishes each file a few minutes after its quarter ends: the same 20 minutes as run.py.
        end = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=20)
        for since, until in steps(job.last_read(), end):
            job.read(since, until)
            if a.dry_run:
                break
        count_failure(False)
        say("Done")
        return 0
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        # No second try now: a busy database is left alone until the next half hour.
        say(f"Failed: {type(e).__name__} {getattr(e, 'returncode', '') or ''}")
    count_failure(True)
    say("This run failed: the next one starts from the same point, so nothing is lost")
    return 1


if __name__ == "__main__":
    sys.exit(main())
