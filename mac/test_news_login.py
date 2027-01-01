import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import news_login as n


class Login(unittest.TestCase):
    def test_keeps_the_pooler_address_and_project(self):
        self.assertEqual(n.news_url("postgresql://postgres.abc:old@pool.example:5432/postgres?sslmode=require", "new"),
                         "postgresql://news_job.abc:new@pool.example:5432/postgres?sslmode=require")

    def test_scrambled_form_hides_the_password(self):
        s = n.scrambled("hunter-two")
        self.assertRegex(s, r"^SCRAM-SHA-256\$4096:[\w+/=]+\$[\w+/=]+:[\w+/=]+$")
        self.assertNotIn("hunter", s)
