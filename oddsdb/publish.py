"""Current prices for the website: `python -m oddsdb.publish --out DIR [--minutes 320] [--branch prices]`.

One small file per coming game the simulator shows, with each book's main spread, total and moneyline, and its main line for
the stats on the player pages. No history and
no alternates: those stay in the private database. The files go to a branch of their own that is replaced every time, so nothing piles up in
the repository and the site isn't rebuilt. The key comes from PROPLINE_API_KEY.

    {"v": 1, "at": "2026-12-26T21:21:22Z", "kickoff": ..., "books": {"fanduel": "FanDuel"}, "players": {id: {"RECY": [["fanduel", 62.5, -110, -110]]}}}

A row is book, line, over, under. A yes-only market such as a first touchdown has no line and its price stands in the over's place.
usage.json at the top holds {"at", "left"}: the requests PropLine said are left until 00:00 UTC, for everything that uses the key.

The game's own markets are in "game", with the same rows: TOTAL is book, line, over, under. SPREAD is book, the home team's line, home price,
away price, and ML is book, null, home price, away price. A price nobody shows is null, and a game without props has empty "players".

"q1" is {player id: {stat: rows}}, the same rows as "players", for first quarter lines.
"links" is {book: its page for this game}. "slips" holds the same shape as the rows' places, {"players": {id: {stat: {book: [over, under]}}},
"game": {stat: {book: [first, second]}}}, with links that put that pick on the book's bet slip (FanDuel and DraftKings).

day/<league>/<ESPN id>.json is where the middle of the books stood through the day, with no book named (day.py).
close/<league>/<ESPN id>.json is where they stood just before the start, kept two months for the bet log (closes.py).

"more", when present, holds the extra books and pick apps in the same rows, apart from the rest; see feeds/CONTRACT.md.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from sim.ingest.ids import normalize
from sim.timeutil import iso, utc

from . import closes, day, registry
from .adapters.common import Error
from .adapters.propline import PropLine
from .match import ALIASES, NEAR, ROOT, TEAMS, first_last, short

FOLDERS = {"nfl": "sim", "nba": "sim-nba"}
YES = ("TD", "FIRST_TD", "FIRST_BASKET", "DOUBLE_DOUBLE")          # shown without the page having a line for them
SPARE = 60                   # below TIGHT it reads every half hour, so requests under this are few
STOP = 20                    # left at which it stops for the day. The Mac's collector shares the key, stops asking at 50 and slows down by itself
DAY, DAY_FULL, QUIET_OK = 86400, 1000, 150  # PropLine's requests a day, and so few left that the collector may rightly be waiting
OTHERS = 5             # requests in an hour, beyond our own, that show the collector: one parlay price is 3, and at its quietest it makes more
TIGHT = 200                  # with this few left it reads every half hour, even close to a game
EVEN = 800                   # the 5-minute pace needs more than SPARE plus this much of the UTC day still to come, so busy days leave the collector its share
GAME = ("SPREAD", "TOTAL", "ML")
AHEAD = 7 * 86400            # games further off have no props
# How long before a start each pace begins, and the paces. A read is about 3 MB on the wire, links included, so of PropLine's limits the
# 1,000 requests a day, shared with the collector, bind first. The fastest pace is kept to the last hours.
SOON, CLOSE = 3 * 3600, 6 * 3600
OFTEN, STEADY, SELDOM = 5 * 60, 15 * 60, 30 * 60
# A paid plan shows as more requests left than the free one's whole day. Its data limit (100 GB a day) is far away, and a read a minute is
# kept to the last hours. Going back to a small plan brings the paces above back by itself.
BIG, FAST = 20_000, 60
# A paid plan also reads often while books are opening player lines, so the first price is seen soon after it appears.
OPENING, OPENS, NEW_FOR = 120, 36 * 3600, 2 * 3600      # the pace, how long before a start to watch, and how long a game counts as just opened
PATIENCE = 3600              # how long reads may fail before the run ends red. The site drops prices after 3 hours
AGREE = 3                    # books with a line needed before saying whether they agree
OFF_LINE = 0.05              # a line this share away from the usual one, and at least 1, puts a book off
OFF_CHANCE = 0.06            # and so does a chance this far from the others' at the same line, the books' cut removed


def coming(root, league, now):
    """[(index row, its game file)] for the games on the site that haven't started."""
    folder = Path(root) / "data" / FOLDERS[league]
    rows = json.loads((folder / "index.json").read_text(encoding="utf-8"))["games"]
    return [(r, json.loads((folder / r["file"]).read_text(encoding="utf-8"))) for r in rows if now < utc(r["kickoff"]).timestamp() < now + AHEAD]


def further(root, now, near):
    """NFL games not on the site's list yet, up to two weeks ahead, for their game lines only. The same request brings them, so they cost nothing.

    Late-season games have no time yet, so `set` is false and only the teams can tell which game it is."""
    path = Path(root) / "data" / "schedule.js"
    if not path.exists():
        return []
    raw, seen = path.read_text(encoding="utf-8"), {str(r["espn"]) for r, _ in near}
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")]).get("nflWeeks", {})
    return [({"espn": str(g["id"]), "kickoff": iso(utc(g["startUtc"])), "home": g["home"], "away": g["away"], "set": g.get("statusText") != "TBD"}, {"players": []}) for w in weeks.values() for g in w
            if g["statusName"] == "STATUS_SCHEDULED" and str(g["id"]) not in seen and now < utc(g["startUtc"]).timestamp() < now + 2 * AHEAD]


class People:
    """The game's players on the site, found by name. A short first name counts (Cam for Cameron) when only one player fits."""
    def __init__(self, players):
        self.full, self.parts = {}, []
        for p in players:
            self.full.setdefault(normalize(p["name"]), set()).add(p["id"])
            self.parts.append((*first_last(p["name"]), p["id"]))

    def find(self, name):
        found = self.full.get(normalize(name))
        if not found:
            wanted = first_last(name)
            found = {i for f, l, i in self.parts if short(wanted, (f, l))}
        return next(iter(found)) if len(found) == 1 else None


SIDES = {"over": 0, "yes": 0, "home": 0, "under": 1, "no": 1, "away": 1}


def _rows(found, books=registry.BOOKS):
    """{key: [[book, line, first price, second price]]} from {(key, book): {line: [first, second]}}, one line for each book, in the order of `books`."""
    out, order = {}, list(books)
    for (key, book), lines in sorted(found.items(), key=lambda x: order.index(x[0][1])):
        # Two main lines at one book: the one whose two sides are priced most alike is the one it leads with.
        line, (a, b) = min(lines.items(), key=lambda x: (1, 0) if None in x[1] else (0, abs(_even(x[1][0]) - _even(x[1][1]))))
        out.setdefault(key, []).append([book, line, a, b])
    return out


def _chance(first, second):
    """The chance of the first side with the books' cut removed, or None without both prices."""
    if first is None or second is None:
        return None
    a, b = (100 / (100 + p) if p > 0 else -p / (100 - p) for p in (first, second))
    return a / (a + b)


def agreement(rows):
    """[state, usual line, books at it, books with a line, the lone book out or None] from one stat's [book, line, first, second] rows,
    or None with fewer than AGREE lines. state: "agree" (none off), "one" (one book off) or "split"."""
    rows = [r for r in rows if r[1] is not None]
    if len(rows) < AGREE:
        return None
    lines = [r[1] for r in rows]
    middle = median(lines)
    usual = min(set(lines), key=lambda x: (-lines.count(x), abs(x - middle), x))
    same = [r for r in rows if r[1] == usual]
    off = [r[0] for r in rows if abs(r[1] - usual) >= max(1, OFF_LINE * abs(usual))]
    chances = {r[0]: p for r in same if (p := _chance(r[2], r[3])) is not None}
    if len(chances) >= AGREE:
        usually = median(chances.values())
        off += [book for book, p in chances.items() if abs(p - usually) >= OFF_CHANCE]
    state = "one" if len(off) == 1 else "split" if off or len(same) < AGREE else "agree"
    return [state, usual, len(same), len(rows), off[0] if state == "one" else None]


def _page(look, game, books):
    """(game rows, player rows, books seen, bet slip links) for the books in `books`."""
    people, shown, props, lines = People(game["players"]), {p["id"]: set(p["stats"]) for p in game["players"]}, {}, {}
    slips = {}
    for q in look.quotes:
        known = registry.lookup(look.source, look.league, q.raw_market)
        if not known or known[1] != "game" or known[2] or q.price is None or q.book not in books or q.side not in SIDES:
            continue
        side = SIDES[q.side]
        if known[0] in GAME:
            line = -q.line if q.side == "away" and q.line else q.line      # a spread is kept from the home team's side
            lines.setdefault((known[0], q.book), {}).setdefault(line, [None, None])[side] = q.price
            if q.slip:
                slips.setdefault((known[0], q.book, line), [None, None])[side] = q.slip
            continue
        if not q.player:
            continue
        who = people.find(q.player) or people.find(ALIASES.get((look.league, q.player), q.player))
        if who is None or known[0] not in shown[who] and known[0] not in YES:
            continue
        line = 0.5 if q.side in ("yes", "no") and known[0] == "TD" else q.line
        props.setdefault(((who, known[0]), q.book), {}).setdefault(line, [None, None])[side] = q.price
        if q.slip:
            slips.setdefault(((who, known[0]), q.book, line), [None, None])[side] = q.slip
    players = {}
    for (who, stat), found in _rows(props, books).items():
        players.setdefault(who, {})[stat] = found
    used = {book for _, book in (*props, *lines)}
    rows = _rows(lines, books)
    taps = {"game": {}, "players": {}}                        # slip links for the very line each row shows
    for stat, found in rows.items():
        for book, line, *_ in found:
            if (stat, book, line) in slips:
                taps["game"].setdefault(stat, {})[book] = slips[stat, book, line]
    for who, stats in players.items():
        for stat, found in stats.items():
            for book, line, *_ in found:
                if ((who, stat), book, line) in slips:
                    taps["players"].setdefault(who, {}).setdefault(stat, {})[book] = slips[(who, stat), book, line]
    return rows, players, {b: name for b, name in books.items() if b in used}, taps


def _quarter(look, game, books):
    """{player id: {stat: [[book, line, over, under]]}} for first quarter player lines, under the full game's stat names.
    They are kept apart from "players", so nothing that reads that takes a quarter's line for the game's."""
    people, shown, props = People(game["players"]), {p["id"]: set(p["stats"]) for p in game["players"]}, {}
    for q in look.quotes:
        known = registry.lookup(look.source, look.league, q.raw_market)
        if not known or known[1] != "1Q" or known[2] or known[0] in YES or q.price is None or q.book not in books or q.side not in SIDES or not q.player:
            continue
        who = people.find(q.player) or people.find(ALIASES.get((look.league, q.player), q.player))
        if who is not None and known[0] in shown[who]:
            props.setdefault(((who, known[0]), q.book), {}).setdefault(q.line, [None, None])[SIDES[q.side]] = q.price
    out = {}
    for (who, stat), found in _rows(props, books).items():
        out.setdefault(who, {})[stat] = found
    return out


def game_file(look, row, game):
    """What the site needs from one game's prices. The extra books and pick apps go under "more", apart from the rest."""
    lines, players, books, slips = _page(look, game, registry.BOOKS)
    at = datetime.fromtimestamp(look.seen_at, timezone.utc)
    page = {"v": 1, "at": iso(at), "kickoff": row["kickoff"], "books": books, "game": lines, "players": players}
    if q1 := _quarter(look, game, books):
        page["q1"] = q1
    if links := {b: url for b, url in look.links.items() if b in books}:
        page["links"] = links
    if slips["game"] or slips["players"]:
        page["slips"] = slips
    if agree := {who: found for who, stats in players.items() if (found := {s: a for s, r in stats.items() if s not in YES and (a := agreement(r))})}:
        page["agree"] = agree
    lines, players, books, _ = _page(look, game, {**registry.MORE_BOOKS, **registry.PICK_APPS})
    for rows in (*lines.values(), *(r for stats in players.values() for r in stats.values())):
        for r in rows:
            if r[0] in registry.PICK_APPS and r[0] not in registry.PRICED_APPS:
                r[2:] = None, None                           # its line is real, its "price" isn't
    if books:
        page["more"] = {"books": books, "pick_apps": [b for b in books if b in registry.PICK_APPS], "game": lines, "players": players}
    return page


def _even(price):
    """How far a price is from even, signed: -110 is -10 and +120 is 20."""
    return price - 100 if price > 0 else price + 100


def _stale(league, page, path, marks):
    """The books that haven't moved since a read some minutes back. A fault here must never cost the prices themselves.

    The test looked at least 5 minutes back, so with faster reads the earlier ones are kept in `marks` until one is old enough to compare with.
    What was already flagged comes from the newest file, at `path`.
    """
    try:
        from . import stale                      # needs numpy and scipy, which the prices themselves don't
        latest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if latest is None:
            return stale.flags(league, page, None)
        seen = marks.setdefault(("stale", str(path)), [])
        if not seen or seen[-1]["at"] != latest["at"]:
            seen.append(latest)
        old = [p for p in seen if utc(page["at"]).timestamp() - utc(p["at"]).timestamp() >= stale.SINCE[0]]
        base = old[-1] if old else latest
        del seen[:max(len(old) - 1, 0)]
        return stale.flags(league, page, {**base, "stale": latest.get("stale", {})})
    except Exception as e:
        print(f"{league}: no stale flags, {type(e).__name__}: {e}", flush=True)
        return {}


def read(root, out, source, now, asked=None, marks=None):
    """Asks once for each league with a coming game and writes its files. Returns (files written, requests left or None, fault).

    marks: what day.py keeps from one read to the next. fault says which league has no prices and why, or is None: its request failed, or a game is close and no file came out of the answer.
    """
    wrote, left, fault = 0, None, None
    marks = {} if marks is None else marks
    names = [*registry.SOURCE_BOOKS[source.name].values()]
    if source.name == "propline":                            # named in the same request, so they cost none of their own
        names += [*registry.MORE_BOOKS, *registry.PICK_APPS]
    for league, folder in FOLDERS.items():
        games = coming(root, league, now)
        if league == "nfl":
            games += further(root, now, games)
        if not games or left is not None and left <= STOP:
            continue
        markets = [m for m, (key, period, alternate) in registry.SOURCES[source.name][league].items() if not alternate and (period == "game" and (key in GAME or registry.subject_kind(key) == "player")
                   or period == "1Q" and source.name == "propline" and registry.subject_kind(key) == "player" and key not in YES)]
        if asked is not None:
            asked.append(league)
        try:
            looks, meta = source.odds(league, markets, list(names), **({"links": True, "main": True} if source.name == "propline" else {}))  # main lines are all the files hold
        except Error as e:
            left = e.meta.left if e.meta.left is not None else left
            fault = f"{league}: {e}"
            print(fault, flush=True)
            continue
        left, written = meta.left if meta.left is not None else left, 0
        for row, game in games:
            same = lambda x: normalize(TEAMS.get(x.home, x.home)) == normalize(row["home"]["name"]) and normalize(TEAMS.get(x.away, x.away)) == normalize(row["away"]["name"])
            look = next((x for x in looks if same(x) and (not row.get("set", True) or abs(x.start_at - utc(row["kickoff"]).timestamp()) <= NEAR) and not x.live), None)
            if not look or not (page := game_file(look, row, game))["books"]:
                continue
            path = Path(out) / league / f"{row['espn']}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            if found := _stale(league, page, path, marks):
                page["stale"] = found
            path.write_text(json.dumps(page, separators=(",", ":")), encoding="utf-8")
            written += 1
            try:
                day.add(out, league, row["espn"], page, marks)
            except Exception as e:      # whatever is wrong with it, the chart's file must not cost the site its prices
                print(f"line's day {league} {row['espn']}: {type(e).__name__} {e}", flush=True)
            try:
                closes.add(out, league, row["espn"], page)
            except Exception as e:
                print(f"close {league} {row['espn']}: {type(e).__name__} {e}", flush=True)
        wrote += written
        if not written and any(utc(r["kickoff"]).timestamp() - now <= CLOSE for r, _ in games):
            fault = f"{league}: no prices for a game about to start"
        print(f"{league}: prices for {written} of {len(games)} games, {left} requests left today, {meta.bytes / 1e6:.2f} MB read", flush=True)
    return wrote, left, fault


def tidy(out, now):
    """Takes away the games that have started."""
    for path in Path(out).glob("*/*.json"):
        if utc(json.loads(path.read_text(encoding="utf-8"))["kickoff"]).timestamp() <= now:
            path.unlink()


def _git(root, *args, **more):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, **more).stdout.strip()


def tried(what, *args, sleep):
    """Runs a step that talks to GitHub, three times if it has to. Returns why it failed, or None: a hiccup there must not end a run of hours."""
    for wait in (5, 20, 0):
        try:
            what(*args)
            return None
        except subprocess.CalledProcessError as e:
            why = f"GitHub refused {what.__name__}: {((e.stderr if isinstance(e.stderr, str) else (e.stderr or b'').decode(errors='replace')).strip().splitlines() or ['no reason given'])[-1]}"
        if wait:
            sleep(wait)
    print(why, flush=True)
    return why


def renew(root):
    """The newest games, which the simulator may have published since."""
    _git(root, "fetch", "--depth", "1", "origin", "main")
    _git(root, "checkout", "FETCH_HEAD", "--", *(f"data/{f}" for f in FOLDERS.values()), "data/schedule.js")


def fetch(root, out, branch):
    """Starts from what the branch holds now: a failed request must not take a league's prices away, nor a restart the closing prices bets are graded on.

    Only a branch that isn't there gives an empty start. Anything else is an error, because the next push replaces the whole branch.
    """
    if not _git(root, "ls-remote", "--heads", "origin", f"refs/heads/{branch}"):
        print(f"starting without a {branch} branch", flush=True)
        return
    _git(root, "fetch", "--depth", "1", "origin", branch)
    archive = subprocess.run(["git", "-C", str(root), "archive", "FETCH_HEAD"], check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(out)], input=archive, check=True)


def push(root, out, branch):
    """Replaces the branch with one commit that has no past."""
    with tempfile.TemporaryDirectory() as t:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(t) / "index")}
        _git(root, f"--work-tree={out}", "add", "-A", "--force", str(out), env=env)
        commit = _git(root, "commit-tree", _git(root, "write-tree", env=env), "-m", "Current player prices", env=env)
    _git(root, "push", "--force", "origin", f"{commit}:refs/heads/{branch}")


def others_at(before, left, asked, now, soon=True):
    """What usage.json keeps to show when the Mac's collector was last seen asking. The run watcher warns when `others_at` is long ago.

    The parlay price check on the site uses the same key, so a request or two that aren't ours prove nothing. Those beyond our own
    `asked` are added up over an hour, and `others_at` moves when there are OTHERS of them. With games hours away the collector may
    ask only about ten an hour, so this can't ignore more than one parlay price. `before` is the last usage.json, or None.
    """
    stamp = iso(datetime.fromtimestamp(int(now), timezone.utc))
    if not soon or not before or "others_at" not in before:     # with no game within a day, the collector may rightly ask little
        return {"others_at": stamp}
    had = before["left"]
    if utc(before["at"]).date() != datetime.fromtimestamp(now, timezone.utc).date():
        if had <= QUIET_OK:                  # it had good reason to be quiet, and may not have started the new day yet
            return {"others_at": stamp}
        had = DAY_FULL
    since, count = before.get("others_since"), before.get("others", 0)
    if not since or now - utc(since).timestamp() >= 3600:
        since, count = stamp, 0
    count += max(had - left - asked, 0)
    if count >= OTHERS:
        return {"others_at": stamp}
    return {"others_at": before["others_at"], "others_since": since, "others": count}


def usage(out):
    path = Path(out) / "usage.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def spent(out, now):
    """Whether the last run stopped today because few requests were left."""
    last = usage(out)
    return bool(last) and utc(last["at"]).date() == datetime.fromtimestamp(now, timezone.utc).date() and last["left"] <= STOP


def pause(root, now, big=False):
    """Seconds until the next read, or None when no game is coming."""
    starts = [utc(r["kickoff"]).timestamp() for league in FOLDERS for r, _ in coming(root, league, now)]
    if not starts:
        return None
    gap = min(starts) - now
    soon, close, later = (FAST, OFTEN, STEADY) if big else (OFTEN, STEADY, SELDOM)
    return soon if gap <= SOON else close if gap <= CLOSE else later


def opening(root, out, now, marks):
    """Whether a game within OPENS has no player lines in its file yet, or got its first ones within NEW_FOR.

    marks keeps, per game, None while waiting and then when the first ones came. Lines already there when a run starts don't count as new.
    """
    seen, found = marks.setdefault(("opening",), {}), False
    for league in FOLDERS:
        for row, _ in coming(root, league, now):
            if utc(row["kickoff"]).timestamp() - now > OPENS:
                continue
            key, path = (league, row["espn"]), Path(out) / league / f"{row['espn']}.json"
            if not (path.exists() and json.loads(path.read_text(encoding="utf-8")).get("players")):
                seen[key] = None
            elif seen.setdefault(key, 0) is None:
                seen[key] = now
            found = found or seen[key] is None or now - seen[key] < NEW_FOR
    return found


def main(argv=None, clock=time.time, sleep=time.sleep, source=None):
    ap = argparse.ArgumentParser(prog="python -m oddsdb.publish", description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--branch", help="push the files to this branch")
    ap.add_argument("--minutes", type=int, default=0, help="keep reading this long while games are coming")
    a = ap.parse_args(argv)
    key = os.environ.get("PROPLINE_API_KEY", "").strip()
    if source is None and not key:
        print("no PROPLINE_API_KEY, so there are no prices")
        return 1
    source, out, until = source or PropLine(key), Path(a.out).resolve(), clock() + a.minutes * 60
    out.mkdir(parents=True, exist_ok=True)
    if a.branch:
        if tried(fetch, a.root, out, a.branch, sleep=sleep):
            return 1                       # the next start is half an hour away at most, and the branch keeps what it has
    if spent(out, clock()):                # a new start must not ask only to learn that
        print("the rest of today's requests are for the collector")
        return 0
    marks = {}
    good, since = False, None              # whether any read worked, and when the reads began to fail
    while True:
        asked = []
        wrote, left, fault = read(a.root, out, source, clock(), asked, marks)
        tidy(out, clock())
        try:
            day.tidy(out, clock())
            closes.tidy(out, clock())
        except OSError as e:
            print(f"old files: {e}", flush=True)
        if left is not None:               # the run watcher warns when the day's requests run low
            now = clock()
            soon = any(utc(r["kickoff"]).timestamp() - now <= DAY for league in FOLDERS for r, _ in coming(a.root, league, now))
            seen = others_at(usage(out), left, len(asked), now, soon)
            (out / "usage.json").write_text(json.dumps({"at": iso(datetime.fromtimestamp(int(now), timezone.utc)), "left": left, **seen}), encoding="utf-8")
        if a.branch and (wrote or left is not None):
            fault = tried(push, a.root, out, a.branch, sleep=sleep) or fault      # the files stay in `out`, so the next push has them
        big = left is not None and left > BIG
        wait = pause(a.root, clock(), big)
        if opening(a.root, out, clock(), marks) and big and wait:
            wait = min(wait, OPENING)
        if wait and left is not None and left <= TIGHT:
            wait = max(wait, SELDOM)
            wait = min(wait, DAY - int(clock()) % DAY + 60)          # the count starts again at 00:00 UTC
        elif wait == OFTEN and left is not None and left <= SPARE + EVEN * (1 - clock() % DAY / DAY):
            wait = STEADY
        good, since = good or not fault, (clock() if since is None else since) if fault else None
        if since is not None and clock() - since >= PATIENCE:
            print(f"no good read for {PATIENCE // 60} minutes. {fault}")
            return 1
        if left is not None and left <= STOP:
            reset = DAY - int(clock()) % DAY + 60
            if wait and clock() + reset <= until:
                sleep(reset)
                continue
            print("the rest of today's requests are for the collector")
            return 0
        if wait is None or clock() + wait > until:
            if not good:
                print(f"no good read. {fault}")
            return 0 if good else 1
        sleep(wait)
        if a.branch:                       # when this fails, the games already here go on being read
            tried(renew, a.root, sleep=sleep)


if __name__ == "__main__":
    sys.exit(main())
