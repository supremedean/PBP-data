"""Copies what the repo knows about our lines, picks and results to this computer. Reads public files only, with no key.

GitHub's list of files gives each one's fingerprint, so only changed files are fetched, and a file that doesn't match its fingerprint is
left for the next round (raw.githubusercontent.com can be a few minutes behind).
"""
import hashlib
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

REPO = "supremedean/PBP-data"
# folder here: (branch, folder there, endings wanted)
WANTED = {"picks": ("main", "data/picks", (".json", ".csv")), "openers": ("openers", "", (".json",)), "price-run": ("price-run", "", (".json",))}


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "play-by-play-sheets"})
    with urllib.request.urlopen(request, timeout=60) as r:
        return r.read()


def fingerprint(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    part.write_bytes(data)
    os.replace(part, path)


def _lines(page):
    return [((None, k), v) for k, v in page["market"].items()] + [((r["player"], r["stat"]), r) for r in page["props"]]


def keep_prices(old, new):
    """`new` with the books' prices of `old` put back where the branch has dropped them. They are the last two numbers of a read."""
    had = dict(_lines(old))
    for key, row in _lines(new):
        for book, reads in row["books"].items():
            before = had.get(key, {}).get("books", {}).get(book, {})
            for k in ("open", "close"):
                if len(reads[k]) == 4 and len(before.get(k, [])) == 6 and before[k][:2] == reads[k][:2]:
                    reads[k] = before[k]
    return new


def sync(folder, fetch=get):
    """Returns (files changed, what went wrong)."""
    folder, changed, errors = Path(folder), 0, []
    for name, (branch, there, endings) in WANTED.items():
        try:
            seen_at = folder / f"{name}.seen.json"
            seen = json.loads(seen_at.read_text(encoding="utf-8")) if seen_at.exists() else {}
            tree = json.loads(fetch(f"https://api.github.com/repos/{REPO}/git/trees/{urllib.parse.quote(f'{branch}:{there}' if there else branch)}?recursive=1"))
            if tree.get("truncated"):
                errors.append(f"{name}: GitHub's list of files was cut short")
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__} {e}")
            continue
        for item in tree["tree"]:
            path = item["path"]
            if item["type"] != "blob" or not path.endswith(endings) or ".." in Path(path).parts or seen.get(path) == item["sha"]:
                continue
            try:
                data = fetch(f"https://raw.githubusercontent.com/{REPO}/{branch}/{urllib.parse.quote(f'{there}/{path}' if there else path)}")
                if fingerprint(data) != item["sha"]:
                    continue
                target = folder / name / path
                if name == "openers" and "/games/" in path and target.exists():
                    data = json.dumps(keep_prices(json.loads(target.read_text(encoding="utf-8")), json.loads(data)), separators=(",", ":"), ensure_ascii=False).encode()
                write(target, data)
            except Exception as e:
                errors.append(f"{name}/{path}: {type(e).__name__} {e}")
                continue
            seen[path] = item["sha"]
            changed += 1
        write(seen_at, json.dumps(seen).encode())
    return changed, errors
