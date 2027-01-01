"""Projections far from every book, which are more often a data fault than an edge. Standard library only; watch.py runs it.

Two kinds of case, for games that haven't started, from the published game files and the current prices (the `prices` branch):
  NFL quarterback   books post his passing yards while we give him under 10 attempts, or our named starter has no passing
                    prop at any book within 3 hours of kickoff
  any player        our projection is over 40% from the middle of 3 or more books on 2 or more stats
The comparison uses the model's own projection where the file has one, because the published number already leans to the line.

Nothing is blocked. The cases are listed on one GitHub issue labeled far-from-books, with a count by week. A new quarterback
case also gets a comment, which is an email, once however often it comes and goes. The others arrive many a day and are
mostly roles changing rather than faults, so they are only added to the list.
"""
import json
import statistics
import time
import urllib.error
import urllib.request
from datetime import timedelta

from .timeutil import EASTERN, iso, utc

PRICES = "https://raw.githubusercontent.com/supremedean/PBP-data/prices/{}/{}.json"
LABEL = "far-from-books"
BOOKS, FAR, STATS = 3, 0.4, 2
SMALL, GAP = 2, 1.5             # below these a 40% gap is half a catch or one steal
ATTEMPTS = 10
CLOSE = timedelta(hours=3)
PRICES_OLD = timedelta(hours=6)
PASSING = ("PASSY", "CMP", "ATT", "PASSTD", "INT")
KEEP = timedelta(weeks=8)
MOST = 100          # cases kept on the issue: GitHub refuses a body over 65,536 characters, about 150 of them
SECONDS = 90        # for all the price files together, so a slow host can't use up the watcher's ten minutes


def cases(league, game, page, at):
    """One game file and its price file: {key: sentence}."""
    out, meta = {}, game["meta"]
    kickoff, priced = utc(meta["kickoff"]), page.get("players") or {}
    if not priced or at - utc(page["at"]) > PRICES_OLD:
        return out
    match = f"{league.upper()} {game['meta']['game'] if league == 'nfl' else meta['home']['abbr'] + ' home'}, {meta['kickoff'][:10]}"
    for p in game["players"]:
        key, books = f"{league} {meta['espn']} {p['id']}", priced.get(p["id"], {})
        if league == "nfl" and p.get("pos") == "QB":
            attempts = p["stats"].get("ATT", {}).get("mean", 0)
            if books.get("PASSY") and attempts < ATTEMPTS:
                out[f"{key} qb"] = f"{p['name']} ({match}): books post his passing yards, we give him {attempts:.0f} attempts."
            if "Expected to start" in p.get("reasons", []) and kickoff - at <= CLOSE and not any(books.get(m) for m in PASSING):
                out[f"{key} qb"] = f"{p['name']} ({match}): we have him starting, and no book has a passing prop on him."
        far = []
        for market, rows in books.items():
            stat = p["stats"].get(market)
            lines = [r[1] for r in rows if r[1] is not None]
            if not stat or len(lines) < BOOKS:
                continue
            middle = statistics.median(lines)
            ours = ((stat.get("line") or {}).get("own") or stat)["q"][2]      # the median of our simulations
            if middle >= SMALL and abs(ours - middle) >= GAP and abs(ours / middle - 1) > FAR:
                far.append(f"{market} {ours:g} against {middle:g}")
        if len(far) >= STATS:
            out[key] = f"{p['name']} ({match}): ours against the books' middle line, {', '.join(sorted(far))}."
    return out


def fetch(league, espn):
    try:
        with urllib.request.urlopen(PRICES.format(league, espn), timeout=10) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:          # no book has this game up
            return None
        raise


def find(at, folders, get=fetch, clock=time.monotonic):
    """folders: {league: the folder with its index.json}. Returns ({key: sentence}, games that could not be read)."""
    out, bad, until = {}, [], clock() + SECONDS
    for league, folder in folders.items():
        for g in json.loads((folder / "index.json").read_text(encoding="utf-8"))["games"]:
            if utc(g["kickoff"]) <= at:
                continue
            if clock() >= until:
                bad.append(f"{league} {g['espn']}: not read, out of time")
                continue
            try:
                page = get(league, g["espn"])
                if page:
                    out |= cases(league, json.loads((folder / g["file"]).read_text(encoding="utf-8")), page, at)
            except Exception as e:      # one bad file must not hide the other games
                bad.append(f"{league} {g['espn']}: {type(e).__name__}")
    return out, bad


def body_of(seen, at):
    """seen: {key: [when first seen, sentence]}."""
    weeks = {}
    for first, text in seen.values():
        day = utc(first).astimezone(EASTERN).date()
        weeks.setdefault(day - timedelta(days=day.weekday()), []).append(text)
    lines = ["Projections far from every book. Each is more often a fault in our data than an edge, so look at the inputs first.",
             "Nothing is blocked. The rules are at the top of sim/farcheck.py."]
    for monday in sorted(weeks, reverse=True):
        lines += ["", f"### Week of {monday}: {len(weeks[monday])}", *(f"- {t}" for t in sorted(weeks[monday]))]
    hidden = json.dumps(seen, separators=(",", ":")).replace(">", "\\u003e")
    return "\n".join(lines + [f"<!-- cases {hidden} -->"])


def read_seen(body):
    start = (body or "").rfind("<!-- cases ")
    return json.loads(body[start + 11:body.rindex(" -->")]) if start >= 0 else {}


def report(found, at, call, owner=None):
    """Adds new cases to the one issue. Comments on new quarterback cases only: each comment is an email."""
    old = next(iter(call(f"issues?labels={LABEL}&state=all&per_page=1")), None)
    seen = read_seen(old["body"]) if old else {}
    new = sorted(set(found) - set(seen))
    if not new:
        return "no change"
    seen = {k: v for k, v in seen.items() if k in found or at - utc(v[0]) < KEEP} | {k: [iso(at), found[k]] for k in new}
    seen = dict(sorted(seen.items(), key=lambda x: x[1][0], reverse=True)[:MOST])
    if not old:
        call("issues", "POST", title="Projections far from the books", body=body_of(seen, at), labels=[LABEL], assignees=[owner] if owner else [])
        return "opened"
    call(f"issues/{old['number']}", "PATCH", body=body_of(seen, at))
    if passers := [k for k in new if k.endswith(" qb")]:
        call(f"issues/{old['number']}/comments", "POST", body="\n".join(["New:", "", *(f"- {found[k]}" for k in passers)]))
    return "added"
