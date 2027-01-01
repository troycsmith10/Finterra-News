"""The 3-hour look back on the Mac: big stories seen across half hours, nothing added twice. Made-up headlines."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402

THINGS = events.load_things()
OUT = {"reuters.com", "bbc.co.uk", "apnews.com"}


def art(title, domain, seen):
    return {"title": title, "url": f"https://{domain}/{seen}", "seendate": seen, "domain": domain, "language": "English"}


A = [art("US strikes hit Cuba as missiles fall on Havana", "reuters.com", "20270101T120000Z"),
     art("Explosions in Havana after US air strikes on Cuba", "bbc.co.uk", "20270101T124500Z"),
     art("Cuba says military targets bombed by United States", "apnews.com", "20270101T133000Z")]


def rows(evs):
    return [{"id": e.id, "seen_at": e.seen_at, "type": e.type, "slug": t.slug, "title": e.title} for e in evs for t in e.about]


class LookBack(unittest.TestCase):
    def test_big_story_needs_the_look_back(self):
        alone = [e for a in A for e in events.to_events([a], THINGS, trusted=OUT)[0]]
        self.assertEqual(alone, [])
        self.assertTrue(events.to_events(A, THINGS, trusted=OUT)[0])

    def test_nothing_is_added_twice(self):
        evs, _ = events.to_events(A, THINGS, trusted=OUT)
        self.assertEqual(events.drop_known(evs, rows(evs)), [])
        # The first report has left the 3 hours: the same story from another outlet is still not new.
        x = art("China bans exports of gallium and germanium", "reuters.com", "20270101T120000Z")
        y = art("China bans exports of gallium, germanium", "bbc.co.uk", "20270101T130000Z")
        first, _ = events.to_events([x], THINGS, trusted=OUT)
        later, _ = events.to_events([y], THINGS, trusted=OUT)
        self.assertEqual((len(first), len(later)), (1, 1))
        self.assertEqual(events.drop_known(later, rows(first)), [])
        self.assertEqual(events.drop_known(later, []), later)


if __name__ == "__main__":
    unittest.main()
