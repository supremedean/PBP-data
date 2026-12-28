"""The published pages must run only the site's own scripts. A wrong hash would leave a blank page, so both are checked."""
import base64
import hashlib
import re
from pathlib import Path

import fetch_and_build

ROOT = Path(__file__).resolve().parents[2]
INLINE = re.compile(r"<script>(.*?)</script>", re.S)


def policy(page):
    return re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', page)[1]


def allowed(code):
    return f"'sha256-{base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()}'"


def check(page):
    scripts = policy(page).split(";")[0].split()
    assert scripts == ["script-src", "'self'", *map(allowed, INLINE.findall(page))]
    assert INLINE.findall(page), "the page's own script went missing"
    assert page.index("Content-Security-Policy") < page.index("<script")
    assert not re.search(r"<[a-z][^<>]*\son[a-z]+=", INLINE.sub("", page)), "an onclick= style handler would be blocked"


def test_build_locks_the_scripts():
    check(fetch_and_build.lock_scripts((ROOT / "template.html").read_text(encoding="utf-8")))


def test_published_pages_are_locked():
    for name in ("index.html", "work.html"):
        check((ROOT / name).read_text(encoding="utf-8"))
