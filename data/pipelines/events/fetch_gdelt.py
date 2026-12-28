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

Translated stream (China data gaps 28 Dec 2026, option D6): GDELT also publishes
YYYYMMDDHHMMSS.translation.gkg.csv.zip, the same columns for stories in 65 other
languages that it machine-translates itself. From those we keep only Chinese-language
stories, with the organisations and themes GDELT found in its English translation
(the headline stays in Chinese: GDELT does not publish translated headlines).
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
C_THEMES, C_LOCATIONS, C_ORGS, C_TRANSLATION = 7, 9, 13, 25
# Translated stories we keep, by GDELT's source-language code.
KEEP_LANGUAGES = {"zho": "Chinese"}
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


def file_url(t: datetime, translated: bool = False) -> str:
    return f"{BASE}{t.strftime('%Y%m%d%H%M%S')}.{'translation.' if translated else ''}gkg.csv.zip"


def source_language(cell: str) -> str | None:
    """TranslationInfo 'srclc:zho;eng:GT-ZHO 1.0' -> 'zho'."""
    for part in cell.split(";"):
        if part.startswith("srclc:"):
            return part[6:].strip() or None
    return None


def countries(cell: str) -> list[str]:
    """V1 Locations 'type#name#CC#adm1#lat#lon#id;...' -> the FIPS country codes named, in order."""
    out = []
    for loc in cell.split(";"):
        f = loc.split("#")
        if len(f) > 2 and f[2] and f[2] not in out:
            out.append(f[2])
    return out


def parse_rows(text: str, translated: bool = False) -> list[dict]:
    """GKG lines -> articles in the shape events.to_events() reads. Rows without a headline are skipped.
    Translated files: only the languages in KEEP_LANGUAGES, with GDELT's English organisations and themes."""
    out = []
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) <= C_EXTRAS:
            continue
        m = _TITLE.search(f[C_EXTRAS])
        url = f[C_URL]
        if not m or not url.startswith(("http://", "https://")):
            continue
        language = "English"
        if translated:
            language = KEEP_LANGUAGES.get(source_language(f[C_TRANSLATION]) or "")
            if not language:
                continue
        tone = None
        try:
            tone = round(float(f[C_TONE].split(",", 1)[0]), 2)
        except ValueError:
            pass
        d = f[C_DATE]
        row = {
            "title": html.unescape(m.group(1)).strip(),
            "url": url,
            "seendate": f"{d[:8]}T{d[8:14]}Z" if len(d) >= 14 else "",
            "domain": f[C_SOURCE],
            "language": language,
            "sourcecountry": None,
            "tone": tone,
        }
        if translated:
            row["orgs"] = [o for o in dict.fromkeys(x.strip() for x in f[C_ORGS].split(";")) if o][:20]
            row["themes"] = [x for x in dict.fromkeys(x.strip() for x in f[C_THEMES].split(";")) if x][:40]
            row["countries"] = countries(f[C_LOCATIONS])[:10]
        out.append(row)
    return out


def read_file(t: datetime, tries: int = 3, translated: bool = False) -> tuple[list[dict], str | None]:
    url = file_url(t, translated)
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r:
                blob = r.read()
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                name = z.namelist()[0]
                text = z.read(name).decode("utf-8", "replace")
            return parse_rows(text, translated), None
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return [], "missing"   # GDELT skips a file now and then
            problem = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, zipfile.BadZipFile, OSError) as e:
            problem = f"{type(e).__name__}: {e}"
    return [], problem


def fetch_all(start: datetime, end: datetime, log=print, translated: bool = False) -> tuple[list[dict], list[dict]]:
    """Reads every 15-minute file in [start, end] (and the translated files too when asked);
    returns (articles, a line per file)."""
    times = file_times(start, end)
    jobs = [(t, False) for t in times] + ([(t, True) for t in times] if translated else [])
    articles: dict[str, dict] = {}
    report: list[dict] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for (t, tr), (rows, problem) in zip(jobs, pool.map(lambda j: read_file(j[0], translated=j[1]), jobs)):
            for a in rows:
                articles.setdefault(a["url"], a)
            line = {"file": t.strftime("%Y-%m-%d %H:%M") + (" translated" if tr else ""), "stories": len(rows), "problem": problem}
            report.append(line)
            if problem:
                log(f"{line['file']}: {problem}", flush=True)
    log(f"Read {len(jobs)} files: {len(articles)} different stories", flush=True)
    return list(articles.values()), report


def parse_time(s: str | None, default: datetime) -> datetime:
    if not s:
        return default
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
