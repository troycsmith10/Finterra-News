"""
The news job on Vercel, every 30 minutes (vercel.json), so the news refreshes when Troy's Mac is off.

Same rules and same steps as mac/refresh_news.py, with three differences:
- Vercel keeps no files between runs, so each run reads the last 3 hours of GDELT files again (the big story rule
  needs them). Files still on the machine from the run before are used again.
- There is no psql here: questions go through psycopg.
- Before adding anything it checks that no other run (the Mac's, or a second start of this one) has read the same
  hours in the meantime. If one has, it adds nothing.

Settings (Vercel, Production): DATABASE_URL, CRON_SECRET (Vercel sends it, so nobody else can start a run),
NEWS_MODE=live. With any other NEWS_MODE it reads and sorts, and loads nothing.
With no DATABASE_URL at all it only tries to read one GDELT file.
"""

from __future__ import annotations

import fcntl
import hmac
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "mac"), str(ROOT / "data" / "pipelines" / "events")]
import fetch_gdelt  # noqa: E402
import refresh_news as mac  # noqa: E402
import run as rules  # noqa: E402

WORK = Path(os.environ.get("NEWS_WORK") or "/tmp/news")
STEP = timedelta(hours=6)      # shorter than on the Mac: one step has to fit well inside 5 minutes
STOP_AFTER = 120               # seconds: no new step after this; the next run carries on from there


class AlreadyRead(Exception):
    """Another run read these hours first."""


class Job(mac.Job):
    def __init__(self, url: str, work: Path, dry_run: bool):
        self.url, self.work, self.dry_run = url, work, dry_run
        self.seen: datetime | None = None

    def connect(self):
        import psycopg
        e = mac.pg_env(self.url)
        # prepare_threshold=None: Supabase's shared pooler does not keep prepared questions.
        c = psycopg.connect(host=e["PGHOST"], port=e["PGPORT"], user=e["PGUSER"], password=e["PGPASSWORD"], dbname=e["PGDATABASE"],
                            sslmode=e["PGSSLMODE"], connect_timeout=20, prepare_threshold=None)
        c.execute("set local lock_timeout = '5s'")
        c.execute("set local statement_timeout = '60s'")
        return c

    def last_read(self) -> datetime | None:
        with self.connect() as c:
            row = c.execute("select last_query_end from public.news_meta where id = 1").fetchone()
        self.seen = row[0] if row else None
        return self.seen

    def save_csv(self, query: str, name: str) -> None:
        part = self.work / (name + ".part")
        with self.connect() as c, part.open("wb") as f, c.cursor().copy(f"copy ({query}) to stdout with csv header") as rows:
            for block in rows:
                f.write(block)
        part.replace(self.work / name)

    def python(self, step: str, *args: str) -> None:
        old = sys.argv
        sys.argv = ["run.py", step, *args, "--translingual", "off", "--company-kinds", "off"]
        try:
            rules.main()
        finally:
            sys.argv = old

    def read(self, since: datetime | None, until: datetime) -> None:
        # Nothing kept from earlier runs: read the 3 hours before as well.
        kept = self.work / "last_hours.json"
        if since and not (kept.exists() and self.covers(since)):
            kept.unlink(missing_ok=True)
            since = since - mac.LOOK_BACK
        super().read(since, until)
        (self.work / "read_to").write_text(mac.iso(until))

    def covers(self, since: datetime) -> bool:
        """The files on this machine are only good when its last run ended where this one starts."""
        f = self.work / "read_to"
        return f.exists() and f.read_text() == mac.iso(since)

    def load(self) -> None:
        with self.connect() as c:
            row = c.execute("select last_query_end from public.news_meta where id = 1 for update").fetchone()
            if (row[0] if row else None) != self.seen:
                raise AlreadyRead
            c.execute((self.work / "load.sql").read_text(encoding="utf-8"))
            self.seen = c.execute("select last_query_end from public.news_meta where id = 1").fetchone()[0]


def run(url: str, dry_run: bool) -> dict:
    WORK.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    with (WORK / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"ok": True, "did": "another run is still going"}
        job = Job(url, WORK, dry_run)
        end = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=20)
        done = 0
        since = job.last_read()
        while since is None or since < end:
            until = end if since is None else min(end, since + STEP)
            try:
                job.read(since, until)
            except AlreadyRead:
                return {"ok": True, "did": "another run read these hours first"}
            done += 1
            since = until
            if dry_run or time.monotonic() - began > STOP_AFTER:
                break
        mac.say(f"{'Practice run: nothing loaded' if dry_run else 'Done'}, {done} step(s), {time.monotonic() - began:.0f} s, {time.process_time():.1f} s of computing since this machine started")
        return {"ok": True, "did": "practice" if dry_run else "loaded", "steps": done}


def reach() -> dict:
    """Before the settings are in: can Vercel read GDELT at all?"""
    t = datetime.now(timezone.utc) - timedelta(minutes=45)
    t = t.replace(minute=t.minute // 15 * 15, second=0, microsecond=0)
    rows, problem = fetch_gdelt.read_file(t, tries=1)
    mac.say(f"Reach check {mac.iso(t)}: {len(rows)} stories, problem: {problem}")
    return {"ok": bool(rows), "did": "reach check", "stories": len(rows)}


def allowed(header: str | None) -> bool:
    secret = os.environ.get("CRON_SECRET") or ""
    return len(secret) >= 16 and hmac.compare_digest((header or "").encode(), f"Bearer {secret}".encode())


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = os.environ.get("DATABASE_URL", "").strip().strip("'\"")
        if url and not allowed(self.headers.get("authorization")):
            return self.reply(401, {"ok": False})
        try:
            self.reply(200, run(url, os.environ.get("NEWS_MODE") != "live") if url else reach())
        except (Exception, SystemExit) as e:  # nothing about the database in the reply, and never its address in the log
            text = traceback.format_exc()
            for secret in {url, mac.pg_env(url)["PGPASSWORD"]} - {""} if url else ():
                text = text.replace(secret, "***")
            mac.say(f"Failed: {type(e).__name__}. The next run starts from the same point, so nothing is lost\n{text}")
            self.reply(500, {"ok": False})

    def reply(self, code: int, body: dict) -> None:
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())
