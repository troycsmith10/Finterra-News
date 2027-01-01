import json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh as r

T = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
SECRET = "a-made-up-secret-for-tests"


class Door(unittest.TestCase):
    def ask(self, env, header=None):
        s = HTTPServer(("127.0.0.1", 0), r.handler)
        threading.Thread(target=s.handle_request, daemon=True).start()
        with mock.patch.dict(os.environ, env), mock.patch.object(r, "run", return_value={"ok": True}) as ran:
            try:
                q = urllib.request.Request(f"http://127.0.0.1:{s.server_port}/api/refresh", headers={"authorization": header} if header else {})
                code = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q).status
            except urllib.error.HTTPError as e:
                code = e.code
        s.server_close()
        return code, ran

    def test_only_vercel_can_start_a_run(self):
        env = {"DATABASE_URL": "postgresql://a:b@c/d", "CRON_SECRET": SECRET}
        for header in (None, "Bearer", "Bearer wrong"):
            code, ran = self.ask(env, header)
            self.assertEqual((code, ran.called), (401, False))
        self.assertEqual(self.ask({**env, "CRON_SECRET": ""}, "Bearer ")[0], 401)

    def test_loads_only_when_live(self):
        env = {"DATABASE_URL": "postgresql://a:b@c/d", "CRON_SECRET": SECRET}
        for mode, dry in (("", True), ("practice", True), ("live", False)):
            code, ran = self.ask({**env, "NEWS_MODE": mode}, f"Bearer {SECRET}")
            self.assertEqual((code, ran.call_args.args[1]), (200, dry))


class LookBack(unittest.TestCase):
    def test_reads_three_hours_again_only_when_nothing_is_kept(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(r.mac.Job, "read") as read:
            j = r.Job("postgresql://a:b@c/d", Path(d), True)
            j.read(T, T + timedelta(minutes=30))
            self.assertEqual(read.call_args.args[0], T - timedelta(hours=3))
            (Path(d) / "last_hours.json").write_text("[]")
            j.read(T + timedelta(minutes=30), T + timedelta(hours=1))
            self.assertEqual(read.call_args.args[0], T + timedelta(minutes=30))
            j.read(T + timedelta(hours=2), T + timedelta(hours=3))   # a gap: what is kept is of no use
            self.assertEqual(read.call_args.args[0], T - timedelta(hours=1))


if __name__ == "__main__":
    unittest.main()
