"""
The events job, in two steps (see .github/workflows/fetch-events.yml):

  python run.py fetch WORK --since 2026-12-01T00:00:00Z [--until ...]
      reads GDELT's 15-minute news files since the last run -> WORK/articles.json, WORK/searches.json
  python run.py build WORK --window-days 14 --max-rows 3000 --run-end ...
      turns them into events -> WORK/load.sql (for psql) and WORK/summary.json

The window and row limit come from the database room check in the workflow:
a small window on the free database, a longer one after upgrading.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import fetch_gdelt  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["fetch", "build"])
    ap.add_argument("work", type=Path)
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--window-days", type=int, default=14)
    ap.add_argument("--max-rows", type=int, default=3000)
    ap.add_argument("--run-end")
    a = ap.parse_args()
    a.work.mkdir(parents=True, exist_ok=True)

    if a.step == "fetch":
        # GDELT publishes each 15-minute file a few minutes after the quarter ends.
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=20)
        end = fetch_gdelt.parse_time(a.until, now)
        start = fetch_gdelt.parse_time(a.since, end - timedelta(hours=12)) - timedelta(minutes=15)   # a little overlap; repeats are skipped
        print(f"Reading GDELT's 15-minute news files from {start.isoformat()} to {end.isoformat()}", flush=True)
        articles, report = fetch_gdelt.fetch_all(start, end)
        (a.work / "articles.json").write_text(json.dumps(articles), encoding="utf-8")
        (a.work / "searches.json").write_text(json.dumps({"from": start.isoformat(), "to": end.isoformat(), "files": report}, indent=1), encoding="utf-8")
        failed = [r for r in report if r["problem"] and r["problem"] != "missing"]
        if report and len(failed) == len(report):
            sys.exit("Could not read any GDELT file; nothing to load")
        return

    articles = json.loads((a.work / "articles.json").read_text(encoding="utf-8"))
    searches = json.loads((a.work / "searches.json").read_text(encoding="utf-8"))
    things = events.load_things()
    evs, counts = events.to_events(articles, things)
    run_end = a.run_end or searches["to"]
    (a.work / "load.sql").write_text(events.to_sql(evs, a.window_days, a.max_rows, run_end, counts), encoding="utf-8")
    summary = {
        "from": searches["from"],
        "to": searches["to"],
        "counts": counts,
        "by_type": collections.Counter(e.type for e in evs).most_common(),
        "on_the_map": sum(e.lon is not None for e in evs),
        "most_mentioned": collections.Counter(t.name for e in evs for t in e.about).most_common(15),
        "files_read": len(searches["files"]),
        "files_with_problems": [f for f in searches["files"] if f.get("problem")],
        "examples": [{"type": e.type, "title": e.title, "domain": e.domain, "tone": e.tone, "sources": 1 + len(e.also),
                      "about": [t.slug for t in e.about]} for e in evs[-60:]],
    }
    (a.work / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("counts", "by_type", "on_the_map", "most_mentioned")}))
    for e in summary["examples"]:
        print(f"  [{e['type']}] {e['title']}  ({e['domain']}; {', '.join(e['about'])})")


if __name__ == "__main__":
    main()
