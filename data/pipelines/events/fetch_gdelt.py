"""
Reads the GDELT Project's Global Knowledge Graph (GKG 2.1) files: one file every
15 minutes listing the English-language news stories GDELT saw in that time,
with each story's headline, link, website and tone.

  http://data.gdeltproject.org/gdeltv2/YYYYMMDDHHMMSS.gkg.csv.zip

Plain public files with no key and no request limit (GDELT's search service,
by contrast, turns busy callers away). A file is about 5 to 15 MB; a 12-hour
run reads 48 of them in about a minute. We keep five columns of each row and
never store the rest. GDELT's terms allow any use, including commercial, with a
citation and a link to gdeltproject.org. Standard library only.
"""

from __future__ import annotations

import html
import io
import re
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

BASE = "http://data.gdeltproject.org/gdeltv2/"
USER_AGENT = "news-events-pipeline/1.0 (python urllib)"
STEP = timedelta(minutes=15)
# Never read more than this in one run (96 files), so a long gap can't use up the free GitHub minutes.
MAX_SPAN = timedelta(hours=24)

# GKG 2.1 columns we use (tab-separated, 27 columns in all).
C_DATE, C_SOURCE, C_URL, C_TONE, C_EXTRAS = 1, 3, 4, 15, 26
_TITLE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.S)


def file_times(start: datetime, end: datetime) -> list[datetime]:
    """The 15-minute marks from start (rounded up) to end (rounded down), at most MAX_SPAN."""
    start = max(start, end - MAX_SPAN)
    t = start.replace(second=0, microsecond=0)
    t += timedelta(minutes=(-t.minute) % 15)
    out = []
    while t <= end:
        out.append(t)
        t += STEP
    return out


def file_url(t: datetime) -> str:
    return f"{BASE}{t.strftime('%Y%m%d%H%M%S')}.gkg.csv.zip"


def parse_rows(text: str) -> list[dict]:
    """GKG lines -> articles in the shape events.to_events() reads. Rows without a headline are skipped."""
    out = []
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) <= C_EXTRAS:
            continue
        m = _TITLE.search(f[C_EXTRAS])
        url = f[C_URL]
        if not m or not url.startswith(("http://", "https://")):
            continue
        tone = None
        try:
            tone = round(float(f[C_TONE].split(",", 1)[0]), 2)
        except ValueError:
            pass
        d = f[C_DATE]
        out.append({
            "title": html.unescape(m.group(1)).strip(),
            "url": url,
            "seendate": f"{d[:8]}T{d[8:14]}Z" if len(d) >= 14 else "",
            "domain": f[C_SOURCE],
            "language": "English",
            "sourcecountry": None,
            "tone": tone,
        })
    return out


def read_file(t: datetime, tries: int = 3) -> tuple[list[dict], str | None]:
    url = file_url(t)
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r:
                blob = r.read()
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                name = z.namelist()[0]
                text = z.read(name).decode("utf-8", "replace")
            return parse_rows(text), None
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return [], "missing"   # GDELT skips a file now and then
            problem = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, zipfile.BadZipFile, OSError) as e:
            problem = f"{type(e).__name__}: {e}"
    return [], problem


def fetch_all(start: datetime, end: datetime, log=print) -> tuple[list[dict], list[dict]]:
    """Reads every 15-minute file in [start, end]; returns (articles, a line per file)."""
    times = file_times(start, end)
    articles: dict[str, dict] = {}
    report: list[dict] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for t, (rows, problem) in zip(times, pool.map(read_file, times)):
            for a in rows:
                articles.setdefault(a["url"], a)
            line = {"file": t.strftime("%Y-%m-%d %H:%M"), "stories": len(rows), "problem": problem}
            report.append(line)
            if problem:
                log(f"{line['file']}: {problem}", flush=True)
    log(f"Read {len(times)} files: {len(articles)} different stories", flush=True)
    return list(articles.values()), report


def parse_time(s: str | None, default: datetime) -> datetime:
    if not s:
        return default
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
