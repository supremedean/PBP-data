"""The price-only run: python -m pricerun.run --out DIR [--minutes 320] [--branch price-run]

Reads the current prices from the `prices` branch, works out one fair number for each prop (combine.py) and keeps it on a branch of its own, so
main and the site aren't touched. One file per game, <league>/<season>-wk<week>/<game>.json:

    {"schema": 1, "league": "nfl", "game": ..., "espn": ..., "season": 2026, "week": 17, "kickoff": ..., "columns": [...],
     "flagged": [...], "paired": {"sim_at": ..., "at": ..., "shapes": ..., "rows": [...], "yes": [...]}, "last": {...}}

`flagged` is the log FLAGS.md grades: each prop side the first time a save saw it flagged, as FLAGGED columns. It is only added to.

`paired` is the first run on prices read after the simulator's latest run, so the two knew about the same things. `last` is the latest run before
kickoff. Nothing is written after kickoff. Raw prices are never saved, only the fair numbers and the flags.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from oddsdb.publish import FOLDERS, ROOT, _git, fetch
from sim.timeutil import iso, utc

from . import combine, grade

LEAGUES = tuple(k for k in combine.SHAPES if k != "version")
SCHEMA = 1
LOOK = 5 * 60              # between looks for new prices
FRESH = 60 * 60            # older prices are not used
FLAGGED = ["player", "name", "stat", "book", "side", "line", "chance", "gain", "moved", "at"]
CLOSE = 3 * 3600           # this near kickoff every new price is kept
APART = 6 * 3600           # further off, `last` is refreshed this often, because each save is a commit
AHEAD = 7 * 86400


def stamp(text):
    return utc(text).timestamp()


def coming(site, league, now):
    """The rows of the site's list for games that haven't started."""
    path = Path(site) / "data" / FOLDERS[league] / "index.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["games"] if path.exists() else []
    return [r for r in rows if now < stamp(r["kickoff"]) < now + AHEAD]


def week(league, row):
    """The NBA's list has no weeks, so its games get the week their saved picks have."""
    if league == "nba":
        from nba.record import week_of
        return week_of(utc(row["kickoff"]))
    return row["week"]


def place(out, league, row):
    return Path(out) / league / f"{row['season']}-wk{week(league, row):02}" / f"{row['game']}.json"


def step(old, row, prices, now):
    """Which of `paired` and `last` this look should write."""
    at, sim = stamp(prices["at"]), stamp(row["as_of"])
    if not now < min(stamp(row["kickoff"]), stamp(prices["kickoff"])) or not now - FRESH <= at <= now:
        return []
    last = stamp(old["last"]["at"]) if old else 0
    if at <= last:
        return []
    paired = at >= sim and not (old and old["paired"] and old["paired"]["sim_at"] == row["as_of"])
    due = paired or stamp(row["kickoff"]) - now <= CLOSE or at - last >= APART
    return ["paired"] * paired + ["last"] * due


def log(flagged, rows, at):
    """The log with this save's new flags added: one for each prop side, its first, at the book offering the most."""
    out, seen = list(flagged), {(f[0], f[2], f[4]) for f in flagged}
    for r in rows:
        x = dict(zip(combine.COLUMNS, r))
        for book, side, line, chance, gain, moved in x["flags"]:      # biggest gain first
            if (x["player"], x["stat"], side) not in seen:
                seen.add((x["player"], x["stat"], side))
                out.append([x["player"], x["name"], x["stat"], book, side, line, chance, gain, moved, at])
    return out


def write(path, page):
    path.parent.mkdir(parents=True, exist_ok=True)
    head = {k: v for k, v in page.items() if k not in ("paired", "last")}
    lines = [json.dumps(head, separators=(",", ":"))[:-1]]
    for k in ("paired", "last"):
        run = page.get(k)
        body = "null" if run is None else json.dumps({x: v for x, v in run.items() if x != "rows"}, separators=(",", ":"))[:-1] + ',"rows":[\n' + ",\n".join(json.dumps(r, separators=(",", ":")) for r in run["rows"]) + "\n]}"
        lines.append(f'"{k}":{body}')
    path.write_text(",\n".join(lines) + "}\n", encoding="utf-8")


def once(site, prices, out, now, leagues=LEAGUES):
    """Runs every game with new prices. Returns the files written."""
    wrote = []
    for league in leagues:
        for row in coming(site, league, now):
            source = Path(prices) / league / f"{row['espn']}.json"
            if not source.exists():
                continue
            try:
                book, path = json.loads(source.read_text(encoding="utf-8")), place(out, league, row)
                old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
                todo = step(old, row, book, now)
                if not todo:
                    continue
                main = json.loads((Path(site) / "data" / FOLDERS[league] / row["file"]).read_text(encoding="utf-8"))
                rows, yes = combine.game(league, book, {p["id"]: p["name"] for p in main["players"]})
                if not rows and not yes:
                    continue
                run = {"sim_at": row["as_of"], "at": book["at"], "saved": iso(datetime.fromtimestamp(now, timezone.utc)), "shapes": combine.SHAPES["version"], "yes": yes, "rows": rows}
                page = {"schema": SCHEMA, "league": league, **{k: row[k] for k in ("game", "espn", "season")}, "week": week(league, row), "kickoff": row["kickoff"], "columns": combine.COLUMNS,
                        "flagged": log((old or {}).get("flagged", []), rows, book["at"]), "paired": (old or {}).get("paired"), "last": None, **{k: run for k in todo}}
                write(path, page)
                wrote.append(path)
            except (KeyError, ValueError, TypeError, OSError) as e:      # one bad file must not cost the other games their run
                print(f"{row['game']}: {type(e).__name__} {e}", flush=True)
    return wrote


def push(root, out, branch, message):
    """Adds a commit to the branch. Its past is kept: the price branch it is made from has none."""
    with tempfile.TemporaryDirectory() as t:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(t) / "index")}
        _git(root, f"--work-tree={out}", "add", "-A", "--force", str(out), env=env)
        tree = _git(root, "write-tree", env=env)
    found = _git(root, "ls-remote", "origin", f"refs/heads/{branch}").split()
    if found:
        _git(root, "fetch", "--depth", "1", "origin", branch)
        if _git(root, "rev-parse", f"{found[0]}^{{tree}}") == tree:
            return
    commit = _git(root, "commit-tree", tree, *(("-p", found[0]) if found else ()), "-m", message)
    _git(root, "push", "origin", f"{commit}:refs/heads/{branch}")


def refresh(root, prices):
    """The newest prices and the newest simulator files."""
    fetch(root, prices, "prices")
    kept = set(_git(root, "ls-tree", "-r", "--name-only", "FETCH_HEAD").splitlines())
    for path in Path(prices).glob("*/*.json"):
        if str(path.relative_to(prices)) not in kept:
            path.unlink()
    _git(root, "fetch", "--depth", "1", "origin", "main")
    _git(root, "checkout", "FETCH_HEAD", "--", *(f"data/{FOLDERS[x]}" for x in LEAGUES), "data/picks")


@contextmanager
def part(trouble, name):
    """Runs one part of a look. Its trouble must not stop the other parts, and is kept until the part works again."""
    try:
        yield
        trouble.pop(name, None)
    except Exception as e:
        trouble[name] = e
        print(f"::warning::{name}: {type(e).__name__} {getattr(e, 'stderr', '') or e}", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m pricerun.run", description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--branch", help="keep the files on this branch; without it nothing is pushed")
    ap.add_argument("--minutes", type=int, default=0, help="keep looking this long while games are coming")
    a = ap.parse_args(argv)
    out, until = Path(a.out).resolve(), time.time() + a.minutes * 60
    out.mkdir(parents=True, exist_ok=True)
    if a.branch and _git(a.root, "ls-remote", "origin", f"refs/heads/{a.branch}"):
        # Starting empty after a failed read would delete every earlier run, so this must work.
        _git(a.root, "fetch", "--depth", "1", "origin", a.branch)
        fetch(a.root, out, a.branch)
        if not any(out.iterdir()):
            raise SystemExit(f"could not read the {a.branch} branch")
    with tempfile.TemporaryDirectory() as prices:
        ungraded, trouble = list(LEAGUES), {}
        while True:
            with part(trouble, "look"):
                refresh(a.root, prices)
                if wrote := once(a.root, prices, out, time.time()):
                    print(f"{iso(datetime.now(timezone.utc))} saved {len(wrote)} games", flush=True)
            for league in list(ungraded):          # once a start, and again at the next look if it fails
                with part(trouble, f"grade {league}"):
                    if grade.update(league, Path(a.root) / "data" / "picks", out):
                        print(f"graded {league}", flush=True)
                    ungraded.remove(league)
            with part(trouble, "push"):
                if a.branch and any(out.iterdir()):
                    push(a.root, out, a.branch, "Price-only run")
            if time.time() + LOOK > until or "push" not in trouble and not any(coming(a.root, x, time.time()) for x in LEAGUES):
                return int(bool(trouble))          # red, so that someone looks
            time.sleep(LOOK)


if __name__ == "__main__":
    sys.exit(main())
