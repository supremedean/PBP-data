"""Our own opening lines, saved before the books' own: python -m openers.run --out DIR [--minutes 320] [--branch openers]

Each league has a module here with

    make(now, have) -> [page]           pages due for a line of ours. `have` is {game: page} saved so far. No book's number may be used.
                                        ours: {at, props_at, model, market, props, early, props_early}; early is true when a book already had a line.
                                        A prop can say so for itself with early: true. It may have `first`, rows for first.py
    first_prices(pages) -> {game: {book: {player id: price}}}    optional: first basket prices from somewhere else than the `prices` branch
    results(pages) -> {(game, player id or "", stat): actual or "void"}   finished games; margin (home minus away) and total under "" and SPREAD, TOTAL, ML
    kickoffs(pages) -> {game: time}     optional, when start times can change
    rework(now, pages) -> [page]        optional: games to make again because of major news, as `make` gives them, each with `why`, a list of
                                        {player, name, team, from, to, seen, by, url}, or without it when they only know more games or reports.
                                        `pages` are saved games no book has posted yet
    rework_props(now, pages) -> [page]  optional: the same for games that are up, where each prop can still change until a book has that prop
    GRADE_EVERY                         optional, seconds between calls of `results`
    RECHECK                             optional, seconds after the start in which a graded game is looked at once a day for stat corrections

and this file does the rest: it saves a line of ours once, lets only `rework` replace it and only until a book has the game up, writes down what each book opened and closed at (lines.py), and
grades (record.py). Files, on a branch of their own: <league>/index.json, <league>/games/<game>.json, <league>/record.json,
<league>/top.json, <league>/log.json (log.py),
<league>/bets/<month>.json. The simulators read none of it.
"""
import argparse
import functools
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from oddsdb.probability import implied
from oddsdb.publish import FOLDERS, ROOT, _git, fetch
from pricerun.combine import SHAPES
from sim.timeutil import iso, utc

from . import first, log, picked, record
from .lines import TRUST, look, usable

LEAGUES = tuple(x for x in ("nba", "nfl") if (Path(__file__).parent / f"{x}.py").exists())
SCHEMA = 1
LOOK = 5 * 60
FRESH = 60 * 60            # older prices are not used
CLOSE = 3 * 3600           # this near kickoff every look at the books is kept
GRADE_EVERY = 30 * 60
TROUBLE = set()          # (league, part) that failed the last time it was called
APART = 2 * 3600           # further off this often, because each save is a commit. First lines are always kept
OVER = 2.5 * 3600          # no game is over sooner
ODDS = 7 * 86400           # how long after a game each book's own prices stay; their source doesn't allow a public archive
GIVE_UP = 5 * 86400        # results that haven't come by now won't
AGAIN = 86400              # how long between looks at a graded game, where a league has RECHECK
LISTED = 8 * 86400         # how long a finished game stays on the list
FIXED = ("line", "over", "avg", "ladder", "early")


@functools.lru_cache
def code(root):
    """The version of the code that is running. A run keeps it, whatever is merged meanwhile."""
    try:
        return _git(root, "rev-parse", "--short=7", "HEAD").strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def stamp(text):
    return utc(text).timestamp()


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def load(out, league):
    pages = {p["game"]: p for p in (json.loads(f.read_text(encoding="utf-8")) for f in sorted((Path(out) / league / "games").glob("*.json")))}
    for _, _, row in (x for p in pages.values() for x in record.rows(p)):
        if row["bet"] and len(row["bet"]) == 7:          # saved before bets had an edge
            row["bet"].append(round(row["bet"][4] - implied(row["bet"][3]), 4))
        if row["bet"] and len(row["bet"]) == 8:          # saved before edges were corrected
            row["bet"] += [None, None]
    for p in pages.values():
        p.setdefault("trust", TRUST.get(league, {}))
    return pages


def merge(old, page):
    """Adds what `make` returned to the saved page. A part that is already saved stays as it is."""
    ours = page["ours"]
    row = lambda x: {k: x[k] for k in ("player", "name", "team", "stat", *FIXED) if k in x} | {"books": {}, "open": None, "close": None, "bet": None}
    new = old or {"schema": SCHEMA, **{k: page[k] for k in ("league", "game", "espn", "season", "week", "kickoff", "home", "away")}, "trust": TRUST.get(page["league"], {}), "ours": {"at": None, "props_at": None}, "market": {}, "props": []}
    if ours.get("who") and ("who" not in new["ours"] or ours.get("props") and not new["props"]):   # the props know today's chances to play
        new["ours"]["who"] = ours["who"]
    if "knew" in ours and not new["market"]:
        new["ours"]["knew"] = ours["knew"]
    if "rest" in ours and not new["props"]:
        new["ours"]["rest"] = ours["rest"]
    if ours.get("market") and not new["market"]:
        new["ours"] |= {"at": ours["at"], "model": ours.get("model"), "early": bool(ours.get("early"))}
        new["market"] = {k: row(v) for k, v in ours["market"].items() if v}
        if ours.get("first"):          # it was made with the game lines, so it has their time
            new["first"] = [{**x, "stat": first.STAT, "books": {}, "open": None, "close": None, "bet": None} for x in ours["first"]]
    if ours.get("props") and not new["props"]:
        new["ours"] |= {"props_at": ours.get("props_at") or ours["at"], "props_model": ours.get("model"), "props_early": bool(ours.get("props_early", ours.get("early")))}
        new["props"] = [row(v) for v in ours["props"]]
    return new


def posted(page, prices):
    """Whether any book has anything on the game, in what we saved or in the newest prices, however old."""
    sold = lambda stats: any(usable(rows, stat) for stat, rows in stats.items())
    return any(r["books"] for r in every(page)) or bool(prices) and (sold(prices.get("game", {})) or any(map(sold, prices.get("players", {}).values())) or bool(first.sold(prices.get("players", {}))))


def every(page):
    """Each row of a page, the first basket included."""
    return [*(row for _, _, row in record.rows(page)), *page.get("first", [])]


def on_sale(page, file):
    """`posted` with the newest price file. One that can't be read counts as a book being up, because then nothing may change."""
    try:
        return posted(page, json.loads(file.read_text(encoding="utf-8")) if file.exists() else None)
    except (AttributeError, TypeError, ValueError):
        return True


def newest(ours):
    return max(stamp(x) for x in (ours["at"], ours["props_at"]) if x)


def who_rests(page, ours):
    """Teams without props of ours because they may rest, as of the newest props."""
    page["ours"].pop("rest", None)
    if ours.get("rest"):
        page["ours"]["rest"] = ours["rest"]


def rework(page, fresh):
    """Replaces our lines with ones that know the news, and keeps the old ones in `versions`. False when a book was up after all.

    Without `why` it is a refresh: a team has played or reported since. Then the old lines are only kept until a book is up, for `undo`."""
    ours, new = fresh["ours"], merge(None, fresh)
    if ours.get("early") or ours.get("props_early") or any(x.get("early") for x in ours.get("props") or []):
        return False
    old = {k: page[k] for k in ("ours", "market", "props", "first") if k in page}
    parts = [k for k in ("market", "props") if new[k]]
    if not parts:
        return False
    mine = {"market": ("at", "model", "early"), "props": ("props_at", "props_model", "props_early")}
    page["ours"] = {**old["ours"], **{k: new["ours"][k] for part in parts for k in mine[part]}, **{k: new["ours"][k] for k in ("who", "knew") if k in new["ours"]}}
    page |= {k: new[k] for k in (*parts, "first") if k in new}
    if "props" in parts:
        who_rests(page, ours)
    brief = lambda rows: {k: [v["line"], v["over"]] for k, v in rows.items()}
    page.setdefault("versions", []).append(old if fresh.get("why") else {**old, "refreshed": True})
    if not fresh.get("why"):
        return True
    page.setdefault("reworked", []).append({"at": ours.get("at") or ours["props_at"], "why": fresh["why"], "before": brief(old["market"]), "after": brief(page["market"])})
    return True


def listed(prices):
    """{(player, stat)} that any book sells in a price file, however old it is."""
    return {(str(who), stat) for who, stats in prices.get("players", {}).items() for stat, rows in stats.items() if usable(rows, stat)}


def swap(page, fresh, sold):
    """Major news on a game that is up: replaces our props no book has yet. The first line stays beside the new one, in `was`. False when nothing changed.

    sold: {(player, stat)} some book has. Each new row carries its own time, `at`, because the others keep theirs."""
    ours, key = fresh["ours"], lambda r: (r["player"], r["stat"])
    early = {key(r) for r in ours.get("props") or [] if r.get("early")} | sold
    fixed = lambda r: bool(r["books"]) or r.get("early") or key(r) in early
    new = {key(r): {**r, "at": ours["props_at"], "model": ours.get("model")} for r in merge(None, fresh)["props"]}
    if ours.get("props_early") or not new:
        return False
    rows, changed = [], 0
    for old in page["props"]:
        if fixed(old):
            rows.append(old)
            new.pop(key(old), None)
            continue
        changed += 1
        older = old.pop("was", [])
        if key(old) in new:
            rows.append({**new.pop(key(old)), "was": [*older, old]})
        else:          # he isn't expected to play, or no longer enough
            page.setdefault("dropped", []).append({**old, "was": older, "dropped": ours["props_at"]} if older else {**old, "dropped": ours["props_at"]})
    more = [r for k, r in new.items() if k not in early]
    if not changed and not more:
        return False
    page["props"] = rows + more
    page["ours"]["who"] = ours.get("who") or page["ours"].get("who", {})
    who_rests(page, ours)
    page.setdefault("reworked", []).append({"at": ours["props_at"], "why": fresh["why"], "part": "props", "props": changed + len(more)})
    return True


def swap_back(page, prices):
    """A book turned out to have had a prop up before we made it again, so the line from before that counts."""
    at, sold = stamp(prices["at"]), listed(prices)
    for i, row in enumerate(page["props"]):
        while row.get("was") and not row["books"] and (row["player"], row["stat"]) in sold and at <= stamp(row["at"]):
            older = row["was"]
            row = page["props"][i] = {**older[-1], **({"was": older[:-1]} if older[:-1] else {})}
    for row in [r for r in page.get("dropped", []) if (r["player"], r["stat"]) in sold and at <= stamp(r["dropped"])]:
        page["dropped"].remove(row)
        page["props"].append({k: v for k, v in row.items() if k != "dropped"})


def olds(page):
    """The first version of each prop that was made again on its own."""
    return [r["was"][0] for r in page["props"] if r.get("was")]


def undo(page, at):
    """A book turned out to have been up before we reworked, so the lines from before that count again."""
    while page.get("versions") and at <= newest(page["ours"]):
        old = page["versions"].pop()
        refreshed = old.pop("refreshed", False)
        if "first" not in old:
            page.pop("first", None)
        page |= old
        if refreshed:
            continue
        next(x for x in reversed(page["reworked"]) if not x.get("undone") and x.get("part") != "props")["undone"] = True


def watch(page, prices, now):
    """One look at the books for one game. Returns True when the page changed."""
    at = stamp(prices["at"])
    if not now < min(stamp(page["kickoff"]), stamp(prices["kickoff"])) or not now - FRESH <= at <= now:
        return False
    seen = page.get("looked")
    if seen and at <= stamp(seen):
        return False
    begun = page.get("versions") and not posted(page, None) and posted(page, prices)
    if begun:
        undo(page, at)
        page["versions"] = [v for v in page["versions"] if not v.get("refreshed")][:1]          # the first one from before news is followed too, to see whether the news helped
    swap_back(page, prices)
    last = not page.get("closed_at") or stamp(page["kickoff"]) - now <= CLOSE or at - stamp(page["closed_at"]) >= APART
    changed, shapes = False, SHAPES.get(page["league"], {})
    never = "9999"        # every line counts as up before ours when `make` saw one already
    for lines in (page, *page.get("versions", [])):
        changed |= _looks(page, lines, prices, shapes, last, never)
        changed |= baskets(lines, first.sold(prices["players"]), prices["at"], stamp(page["kickoff"]) - now <= CLOSE)
    if changed or begun:
        page["looked"] = prices["at"]
        if last:
            page["closed_at"] = prices["at"]
    return bool(changed or begun)


def baskets(lines, books, at, last):
    """One look at the first basket prices, for a page or one of its older versions."""
    ours = lines["ours"]
    return first.look(lines.get("first", []), books, at, "9999" if ours.get("early") else ours["at"] or "9999", last)


def _looks(page, lines, prices, shapes, last, never):
    """`lines` is the page itself or one of its older versions, which hold only our lines: the league and the kickoff are the page's."""
    changed, ours, trust = False, lines["ours"], page["trust"]
    for stat, row in lines["market"].items():
        changed |= look(row, stat, prices.get("game", {}).get(stat, []), prices["at"], never if ours.get("early") else ours["at"], None, last, trust.get("game"))
    rows = [*lines["props"], *olds(lines)]
    for row in rows:
        changed |= look(row, row["stat"], prices["players"].get(str(row["player"]), {}).get(row["stat"], []), prices["at"], never if ours.get("props_early") or row.get("early") else row.get("at") or ours["props_at"], shapes.get(row["stat"]), last, trust.get(row["stat"], trust.get("props")))
    for row in rows:
        if row["bet"] and (now := log.worth(page["league"], row["stat"], prices["players"].get(str(row["player"]), {}).get(row["stat"], []), row["bet"][2], row["bet"][1], row["bet"][3], prices["at"], page["kickoff"])):
            changed |= now != row.get("worth")
            row["worth"] = now
    return changed


def _nfl_file(root, game):
    """The simulator's own file of an NFL game, whichever week folder it is in."""
    return next(iter((Path(root) / "data" / "sim").glob(f"*/{game}.json")), None)


def forward(page, prices, book, root, now):
    """Everything the forward log takes from one look at one game. book: {"bets": [...], "news": {...}, "listed": {...}}. Returns True when it changed."""
    at = stamp(prices["at"])
    if not now < min(stamp(page["kickoff"]), stamp(prices["kickoff"])) or not now - FRESH <= at <= now:
        return False
    listed = book.setdefault("listed", {})          # logs from before group D don't have it
    size, version = (len(book["bets"]), len(book["news"]), len(listed)), code(root)
    book["bets"] += log.opened(page, prices["at"], book["bets"], version)
    book["bets"] += log.catches(page, prices["at"], book["bets"], version)
    sim = Path(root) / "data" / FOLDERS[page["league"]] / "games" / f"{page['game']}.json"
    news = sim.with_name(f"{page['game']}.updates.json")
    read = lambda path: json.loads(path.read_text(encoding="utf-8"))
    if page["league"] == "nfl" and (now_sim := _nfl_file(root, page["game"])):
        book["bets"] += log.windy(page, read(now_sim), prices, book["bets"], version)
    if page["league"] == "nba" and sim.exists() and news.exists():
        book["bets"] += log.after_news(page, read(sim), read(news)["updates"], prices, book["bets"], book["news"], page["trust"].get("props"), version)
    picks = Path(root) / "data/picks" / page["league"] / "days" / f"{record.day(page)}.json"
    if picks.exists():
        book["bets"] += log.daily(page, json.loads(picks.read_text(encoding="utf-8")), prices, listed, version)
    if mine := next((Path(root) / "data/picks" / page["league"]).glob(f"*-wk*/{page['game']}.json"), None):
        book["bets"] += log.flagged(page, read(mine), prices, book["bets"], version)
    return log.follow(book["bets"], page, prices) or size != (len(book["bets"]), len(book["news"]), len(listed))


def settle(pages, found, now):
    """Writes results, or corrects them. A player missing from a finished game never played, so his bets are void."""
    done = []
    for page in pages:
        if (page["game"], "", "TOTAL") not in found:
            continue
        for who, stat, row in (x for lines in (page, *page.get("versions", [])) for x in record.rows(lines)):
            row["result"] = found.get((page["game"], who or "", stat), "void")
        for row in olds(page):
            row["result"] = found.get((page["game"], row["player"], row["stat"]), "void")
        for row in (r for lines in (page, *page.get("versions", [])) for r in lines.get("first", [])):
            if (page["game"], "", first.STAT) in found:          # who started is known, so anyone missing didn't
                row["result"] = found.get((page["game"], row["player"], first.STAT), "void")
        page["graded"] = iso(datetime.fromtimestamp(now, timezone.utc))
        done.append(page)
    return done


def forget(page):
    """Drops each book's own prices. The lines, the fair chances and the price of our bet stay. Returns True when there were any."""
    found = False
    for row in (x for lines in (page, *page.get("versions", [])) for x in (*every(lines), *olds(lines))):
        for book in row["books"].values():
            for k in ("open", "close"):
                found |= len(book[k]) > 4
                book[k] = book[k][:4]
    return found


def push(root, out, branch, message):
    """Replaces the branch with one commit that has no past, or old prices could still be read there. Never with fewer games than it has."""
    with tempfile.TemporaryDirectory() as t:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(t) / "index")}
        _git(root, f"--work-tree={out}", "add", "-A", "--force", str(out), env=env)
        tree = _git(root, "write-tree", env=env)
    now = (_git(root, "ls-remote", "origin", f"refs/heads/{branch}").split() or [""])[0]
    if now:
        _git(root, "fetch", "--depth", "1", "origin", branch)
        files = lambda x: {f for f in _git(root, "ls-tree", "-r", "--name-only", x).splitlines() if "/games/" in f or f.endswith("/log.json")}
        if lost := files(now) - files(tree):
            raise ValueError(f"not saved, because {len(lost)} files would be lost: {sorted(lost)[:3]}")
    commit = _git(root, "commit-tree", tree, "-m", message)
    _git(root, "push", f"--force-with-lease=refs/heads/{branch}:{now}", "origin", f"{commit}:refs/heads/{branch}")


def index(out, league, pages, now):
    keep = [p for p in pages.values() if stamp(p["kickoff"]) > now - LISTED]
    rows = [{"game": p["game"], "espn": p["espn"], "season": p["season"], "week": p["week"], "kickoff": p["kickoff"], "home": p["home"], "away": p["away"], "file": f"games/{p['game']}.json",
             "ours_at": p["ours"]["at"], "props_at": p["ours"]["props_at"], "props": len(p["props"]), "open": sum(bool(r["open"]) for _, _, r in record.rows(p)), "graded": p.get("graded"), "reworked": next((x["at"] for x in reversed(p.get("reworked", [])) if not x.get("undone")), None),
             "lines": {k: [v["line"], v["over"], *(v["open"][1:3] if v["open"] else [None, None]), *(v["close"][1:3] if v["close"] else [None, None])] for k, v in p["market"].items()}}
            for p in sorted(keep, key=lambda p: (p["kickoff"], p["game"]))]
    dump(Path(out) / league / "index.json", {"schema": SCHEMA, "league": league, "games": rows})


def attempt(what, otherwise, league, *args):
    """Calls one part of a league's module. Its trouble must not cost the lines already made or the look at the books."""
    try:
        found = what(*args)
        TROUBLE.discard((league, what.__name__))
        return found
    except Exception as e:
        TROUBLE.add((league, what.__name__))
        print(f"::warning::{league} {what.__name__}: {type(e).__name__} {e}", flush=True)
        return otherwise


def once(league, module, prices, out, now, results=True, root=ROOT):
    """One round for one league. Returns how many games changed."""
    pages, changed = load(out, league), set()
    path = Path(out) / league / "log.json"
    book = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"schema": SCHEMA, "bets": [], "news": {}}
    for page in attempt(module.make, [], league, datetime.fromtimestamp(now, timezone.utc), pages):
        if stamp(page["kickoff"]) > now:
            before = json.dumps(pages.get(page["game"]))
            pages[page["game"]] = merge(pages.get(page["game"]), page)
            if json.dumps(pages[page["game"]]) != before:
                changed.add(page["game"])
                dump(Path(out) / league / "games" / f"{page['game']}.json", pages[page["game"]])      # kept whatever happens next
    open_ = [p for p in pages.values() if not p.get("graded")]
    if hasattr(module, "kickoffs"):
        for game, at in attempt(module.kickoffs, {}, league, open_).items():
            if pages[game]["kickoff"] != at:
                pages[game]["kickoff"] = at
                changed.add(game)
    for page in open_:
        source = Path(prices) / league / f"{page['espn']}.json"
        if source.exists():
            try:
                looked = json.loads(source.read_text(encoding="utf-8"))
                if watch(page, looked, now):
                    changed.add(page["game"])
                if attempt(forward, False, league, page, looked, book, root, now):
                    changed.add(page["game"])
                TROUBLE.discard((league, page["game"]))
            except (KeyError, ValueError, TypeError) as e:      # one bad file must not cost the other games, but the run ends red
                TROUBLE.add((league, page["game"]))
                print(f"::warning::{page['game']}: {type(e).__name__} {e}", flush=True)
    held = book.setdefault("closing", {})
    noted = attempt(picked.closing, False, league, league, root, prices, held, now)
    if results:
        noted |= attempt(picked.graded, False, league, league, root, book["bets"], held, code(root))
    if hasattr(module, "first_prices"):
        coming = [p for p in open_ if p.get("first") and stamp(p["kickoff"]) > now]
        for game, books in (attempt(module.first_prices, {}, league, coming) if coming else {}).items():
            for lines in (pages[game], *pages[game].get("versions", [])):
                if baskets(lines, books, iso(datetime.fromtimestamp(now, timezone.utc)), stamp(pages[game]["kickoff"]) - now <= CLOSE):
                    changed.add(game)
    if hasattr(module, "rework"):
        free = [p for p in open_ if stamp(p["kickoff"]) > now and p["market"] and not on_sale(p, Path(prices) / league / f"{p['espn']}.json")]
        for fresh in attempt(module.rework, [], league, datetime.fromtimestamp(now, timezone.utc), free) if free else []:
            if rework(pages[fresh["game"]], fresh):
                changed.add(fresh["game"])
    if hasattr(module, "rework_props"):
        some = {}
        for p in open_:
            file = Path(prices) / league / f"{p['espn']}.json"
            if stamp(p["kickoff"]) > now and any(not r["books"] for r in p["props"]) and on_sale(p, file):
                try:
                    some[p["game"]] = listed(json.loads(file.read_text(encoding="utf-8"))) if file.exists() else set()
                except (AttributeError, TypeError, ValueError):          # what can't be read may have any of them
                    continue
        for fresh in attempt(module.rework_props, [], league, datetime.fromtimestamp(now, timezone.utc), [pages[g] for g in some]) if some else []:
            if swap(pages[fresh["game"]], fresh, some[fresh["game"]]):
                changed.add(fresh["game"])
    over = [p for p in open_ if OVER < now - stamp(p["kickoff"]) < GIVE_UP]
    over += [p for p in pages.values() if p.get("graded") and now - stamp(p["kickoff"]) < getattr(module, "RECHECK", 0) and now - stamp(p["graded"]) >= AGAIN]
    if results and over:
        found = attempt(module.results, {}, league, over)
        changed |= {p["game"] for p in settle(over, found, now)}
        log.settle(book["bets"], found)
    noted |= log.judge(book, iso(datetime.fromtimestamp(now, timezone.utc)))
    changed |= {p["game"] for p in pages.values() if now - stamp(p["kickoff"]) > ODDS and forget(p)}
    for game in changed:
        dump(Path(out) / league / "games" / f"{game}.json", pages[game])
    file = Path(out) / league / "top.json"
    days = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    known = len(days)
    # Later games of the day may still open or change, but only bets from before its first game are in the running.
    begun = {record.day(p) for p in pages.values() if stamp(p["kickoff"]) <= now}
    record.pick_top([p for p in pages.values() if record.day(p) in begun], days)
    if len(days) > known:
        dump(file, days)
    if book["bets"] or book["news"] or book.get("listed") or held:
        dump(path, book)
    if changed or noted or len(days) > known or not (Path(out) / league / "record.json").exists():
        index(out, league, pages, now)
        for month, bets in record.ledger(pages.values(), [x for x in book["bets"] if x["group"] not in "DEFGH"]).items():
            dump(Path(out) / league / "bets" / f"{month}.json", {"schema": SCHEMA, "columns": record.BET, "bets": bets})
        totals = log.build(book["bets"], book["news"], book.get("listed"), book.get("judged"))
        totals["E"]["looks"] = picked.looks([x for x in book["bets"] if x["group"] == "E"])
        dump(Path(out) / league / "record.json", {"league": league, "updated": iso(datetime.fromtimestamp(now, timezone.utc)), **record.build(pages.values(), days), "first_basket": first.build(pages.values()), "log": totals})
    return len(changed) + len(days) - known + noted


def refresh(root, prices):
    """The newest prices and the newest simulator files."""
    fetch(root, prices, "prices")
    kept = set(_git(root, "ls-tree", "-r", "--name-only", "FETCH_HEAD").splitlines())
    for path in Path(prices).glob("*/*.json"):
        if str(path.relative_to(prices)) not in kept:
            path.unlink()
    _git(root, "fetch", "--depth", "1", "origin", "main")
    _git(root, "checkout", "FETCH_HEAD", "--", *(f"data/{FOLDERS[x]}" for x in LEAGUES), *(f"data/picks/{x}" for x in LEAGUES), "data/schedule.js", "data/props.json", "data/news")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m openers.run", description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--branch", help="keep the files on this branch; without it nothing is pushed")
    ap.add_argument("--leagues", nargs="+", default=LEAGUES, choices=LEAGUES)
    ap.add_argument("--minutes", type=int, default=0, help="keep looking this long")
    a = ap.parse_args(argv)
    out, until = Path(a.out).resolve(), time.time() + a.minutes * 60
    out.mkdir(parents=True, exist_ok=True)
    if a.branch and _git(a.root, "ls-remote", "origin", f"refs/heads/{a.branch}"):
        # Starting empty after a failed read would delete every line saved before, so this must work.
        _git(a.root, "fetch", "--depth", "1", "origin", a.branch)
        fetch(a.root, out, a.branch)
        if not any(out.iterdir()):
            raise SystemExit(f"could not read the {a.branch} branch")
    modules, graded, waiting = {x: importlib.import_module(f"openers.{x}") for x in a.leagues}, {}, 0
    with tempfile.TemporaryDirectory() as prices:
        while True:
            total = 0
            try:
                TROUBLE.add(("both leagues", "refresh"))          # until it has worked
                refresh(a.root, prices)
                TROUBLE.discard(("both leagues", "refresh"))
                for league, module in modules.items():
                    every = getattr(module, "GRADE_EVERY", GRADE_EVERY)
                    grade = time.time() - graded.get(league, 0) >= every
                    try:
                        total += once(league, module, prices, out, time.time(), grade, a.root)
                        TROUBLE.discard((league, "look"))
                        if grade:
                            graded[league] = time.time() - (every - GRADE_EVERY if (league, "results") in TROUBLE else 0)      # sooner after a failure
                    except Exception as e:      # one league's trouble must not stop the other
                        TROUBLE.add((league, "look"))
                        print(f"::warning::{league}: {type(e).__name__} {e}", flush=True)
                waiting += total          # a push that fails is tried again at the next look
                if a.branch and waiting:
                    push(a.root, out, a.branch, f"Openers: {waiting} games")
                waiting = 0
                if total:
                    print(f"{iso(datetime.now(timezone.utc))} saved {total} games", flush=True)
            except (OSError, ValueError, subprocess.CalledProcessError) as e:
                print(f"will try again: {type(e).__name__} {getattr(e, 'stderr', '') or e}", flush=True)
            if time.time() + LOOK > until:
                return int(bool(waiting or TROUBLE))      # red, so that someone looks
            time.sleep(LOOK)


if __name__ == "__main__":
    sys.exit(main())
