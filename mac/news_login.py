#!/usr/bin/env python3
"""
Once, by hand, after db/news_login.sql: gives the news job's own database login a new password, checks it, and puts it
in ~/.finterra/news.env in place of the owner's. The database gets only the scrambled form (SCRAM), so the
password is in no log. --copy puts the two settings Vercel needs on the clipboard.
"""
import base64, hashlib, hmac, os, secrets, subprocess, sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh_news as r


def scrambled(password: str) -> str:
    salt, n = os.urandom(16), 4096
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, n)
    stored = hashlib.sha256(hmac.digest(key, b"Client Key", "sha256")).digest()
    b = lambda x: base64.b64encode(x).decode()
    return f"SCRAM-SHA-256${n}:{b(salt)}${b(stored)}:{b(hmac.digest(key, b'Server Key', 'sha256'))}"


def news_url(owner: str, password: str) -> str:
    """The same address with the news login. Supabase's pooler wants login.project."""
    u = urlsplit(owner)
    project = u.username.partition(".")[2]
    return urlunsplit(u._replace(netloc=f"news_job{'.' + project if project else ''}:{password}@{u.hostname}:{u.port or 5432}"))


def ask(url: str, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(["psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", *args], input=stdin, env=r.Job(url, Path("."), True).env, check=True, timeout=60,
                          capture_output=True, text=True).stdout.strip()


def main() -> None:
    url = r.read_settings(r.SETTINGS)["DATABASE_URL"]
    if not urlsplit(url).username.startswith("news_job"):
        password = secrets.token_hex(24)
        new = news_url(url, password)
        ask(url, "-f", "-", stdin=f"alter role news_job with login password '{scrambled(password)}';")
        if ask(new, "-c", "select current_user") != "news_job":
            sys.exit("The new login did not work: nothing changed on this Mac")
        part = r.SETTINGS.with_suffix(".part")
        part.touch(mode=0o600)
        part.write_text(f"DATABASE_URL={new}\n")
        part.replace(r.SETTINGS)
        url = new
        print("The news job on this Mac now uses its own login")
    if "--copy" in sys.argv:
        subprocess.run(["pbcopy"], input=f"DATABASE_URL={url}\nCRON_SECRET={secrets.token_hex(24)}".encode(), check=True)
        print("Copied for Vercel")


if __name__ == "__main__":
    main()
