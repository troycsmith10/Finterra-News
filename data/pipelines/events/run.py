"""
The events job, in two steps (see .github/workflows/fetch-events.yml):

  python run.py fetch WORK --since 2026-12-01T00:00:00Z [--until ...]
      reads GDELT's 15-minute news files since the last run -> WORK/articles.json, WORK/searches.json
  python run.py build WORK --window-days 14 --max-rows 3000 --run-end ...
      turns them into events -> WORK/load.sql (for psql) and WORK/summary.json.
      When WORK/subjects.csv is there (the workflow saves it from subjects.sql), stories are also
      tagged to every listed or site-owning company and every named site in the database.

The window and row limit come from the database room check in the workflow:
a small window on the free database, a longer one after upgrading.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import fetch_gdelt  # noqa: E402


def recent_stories(path: Path) -> list[dict]:
    """What the database already holds from the last two days (saved by the workflow), one row a country a story:
    seen_at, type, slug, title. Only stories naming
    nothing but countries (the ones the rule limits). Lets hourly runs share the big story rule's daily limit. No file: no limits carried over."""
    if not path.exists():
        return []
    return [r for r in events.read_csv(path)
            if r.get("seen_at") and r.get("slug") and not events.ECONOMY.search(r.get("title") or "")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["fetch", "build"])
    ap.add_argument("work", type=Path)
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--window-days", type=int, default=14)
    ap.add_argument("--max-rows", type=int, default=3000)
    ap.add_argument("--run-end")
    # Company news kinds (deals, results, projects, courts, leadership) go live with the site that can show them:
    # the repository variable NEWS_COMPANY_KINDS=on switches them on (off: those stories are counted, not kept).
    ap.add_argument("--company-kinds", choices=["on", "off"], default=os.environ.get("NEWS_COMPANY_KINDS") or "off")
    # Chinese-language stories from GDELT's translated files (China data gaps, option D6). "survey" (the
    # default) reads them and reports what they would add without loading any; "on" loads them.
    ap.add_argument("--translingual", choices=["off", "survey", "on"], default=os.environ.get("NEWS_TRANSLINGUAL") or "survey")
    a = ap.parse_args()
    a.work.mkdir(parents=True, exist_ok=True)

    if a.step == "fetch":
        # GDELT publishes each 15-minute file a few minutes after the quarter ends.
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=20)
        end = fetch_gdelt.parse_time(a.until, now)
        start = fetch_gdelt.parse_time(a.since, end - timedelta(hours=12)) - timedelta(minutes=15)   # a little overlap; repeats are skipped
        print(f"Reading GDELT's 15-minute news files from {start.isoformat()} to {end.isoformat()}", flush=True)
        articles, report = fetch_gdelt.fetch_all(start, end, translated=a.translingual != "off")
        (a.work / "articles.json").write_text(json.dumps(articles), encoding="utf-8")
        (a.work / "searches.json").write_text(json.dumps({"from": start.isoformat(), "to": end.isoformat(), "files": report}, indent=1), encoding="utf-8")
        failed = [r for r in report if r["problem"] and r["problem"] != "missing"]
        if report and len(failed) == len(report):
            sys.exit("Could not read any GDELT file; nothing to load")
        return

    articles = json.loads((a.work / "articles.json").read_text(encoding="utf-8"))
    searches = json.loads((a.work / "searches.json").read_text(encoding="utf-8"))
    subjects_csv = a.work / "subjects.csv"
    things = events.load_things(subjects_csv=subjects_csv)
    index_size = things.index.size if things.index is not None else 0
    print(f"Names to look for: {len(things)} patterns + {index_size} database names"
          + ("" if index_size else " (no subjects.csv: search list and companies.json only)"), flush=True)
    evs, counts = events.to_events(articles, things, company_kinds=a.company_kinds == "on", translated=a.translingual == "on",
                                    recent=recent_stories(a.work / "recent.csv"))
    known = a.work / "known.csv"   # saved by mac/refresh_news.py, whose runs look back over hours already read
    if known.exists():
        before = len(evs)
        evs = events.drop_known(evs, events.read_csv(known))
        counts["already_held"] = before - len(evs)
        counts["events"] = len(evs)
    print(f"Chinese-language stories: {a.translingual}", flush=True)
    print(f"Company news kinds: {a.company_kinds}", flush=True)
    run_end = a.run_end or searches["to"]
    (a.work / "load.sql").write_text(events.to_sql(evs, a.window_days, a.max_rows, run_end, counts), encoding="utf-8")
    summary = {
        "from": searches["from"],
        "to": searches["to"],
        "counts": counts,
        "by_type": collections.Counter(e.type for e in evs).most_common(),
        "on_the_map": sum(e.lon is not None for e in evs),
        "most_mentioned": collections.Counter(t.name for e in evs for t in e.about).most_common(15),
        "database_names": index_size,
        "tagged_by_kind": collections.Counter(t.kind for e in evs for t in e.about).most_common(),
        "stories_naming_a_company": sum(any(t.kind == "company" for t in e.about) for e in evs),
        "files_read": len(searches["files"]),
        "chinese_language_stream": {"mode": a.translingual, **events.translated_survey(articles, things)},
        "files_with_problems": [f for f in searches["files"] if f.get("problem")],
        "examples": [{"type": e.type, "title": e.title, "domain": e.domain, "tone": e.tone, "sources": 1 + len(e.also),
                      "about": [t.slug for t in e.about], "big_story": e.bare} for e in evs[-60:]],
        # Every company and site tag with the words that made it, so a wrong tag is easy to spot and stop.
        "company_and_site_tags": [{"title": e.title, "type": e.type, "tags": {t.slug: e.matched.get(t.slug) for t in e.about if t.kind in ("company", "site")}}
                                  for e in evs if any(t.kind in ("company", "site") for t in e.about)][-300:],
    }
    (a.work / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("counts", "by_type", "on_the_map", "most_mentioned", "tagged_by_kind", "stories_naming_a_company")}))
    for e in summary["examples"]:
        print(f"  [{e['type']}{', big story' if e['big_story'] else ''}] {e['title']}  ({e['domain']}; {', '.join(e['about'])})")
    print("Company and site tags (the headline's words -> our page):")
    for e in summary["company_and_site_tags"]:
        print(f"  [{e['type']}] {e['title']}  <- " + "; ".join(f"{w!r} -> {s}" for s, w in e["tags"].items()))


if __name__ == "__main__":
    main()
