import os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh_news as r

T = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)


class Steps(unittest.TestCase):
    def test_short_gap_is_one_read(self):
        self.assertEqual(r.steps(T - timedelta(minutes=30), T), [(T - timedelta(minutes=30), T)])

    def test_long_sleep_is_read_without_gaps(self):
        out = r.steps(T - timedelta(hours=60), T)
        self.assertEqual((out[0][0], out[-1][1]), (T - timedelta(hours=60), T))
        for (a, b), nxt in zip(out, out[1:] + [None]):
            self.assertLessEqual(b - a, r.STEP)
            if nxt:
                self.assertEqual(b, nxt[0])

    def test_very_long_gap_stops_at_the_limit(self):
        out = r.steps(T - timedelta(days=60), T)
        self.assertEqual(len(out), r.MAX_STEPS)
        self.assertTrue(all(b - a <= r.STEP for a, b in out))

    def test_never_read(self):
        self.assertEqual(r.steps(None, T), [(None, T)])


class Settings(unittest.TestCase):
    def test_address_is_split_for_libpq(self):
        e = r.pg_env("postgresql://post.ref:p%40ss%2Fw@host.example:6543/postgres?sslmode=verify-full")
        self.assertEqual((e["PGHOST"], e["PGPORT"], e["PGUSER"], e["PGPASSWORD"], e["PGDATABASE"], e["PGSSLMODE"]),
                         ("host.example", "6543", "post.ref", "p@ss/w", "postgres", "verify-full"))

    def test_open_file_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "news.env"
            p.write_text("DATABASE_URL=postgresql://a:b@c/d\n")
            os.chmod(p, 0o644)
            with self.assertRaises(SystemExit):
                r.read_settings(p)
            os.chmod(p, 0o600)
            self.assertEqual(r.read_settings(p)["DATABASE_URL"], "postgresql://a:b@c/d")


if __name__ == "__main__":
    unittest.main()
