"""Makes the private tracking sheets: python -m sheets.run [--home DIR] [--out DIR] [--once]. README.md says what is in them."""
import argparse
import csv
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from oddsdb import db as odds
from oddsdb import aside, extract
from sim.ingest.ids import normalize
from sim.timeutil import EASTERN, iso, utc

from . import files, pickem, rows, sync

EVERY = 30 * 60
SETTLED = 10 * 86400            # box scores are corrected for up to eight days, so no game is final sooner


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _pages(folder, league, pattern):
    return {p["espn"]: p for p in map(_json, sorted((folder / league).glob(pattern))) if "espn" in p}


def _known(folder, league):
    """(results, places in the day's ten, places in the openers' daily 25), as rows.game wants them."""
    results, ranks, top = {}, {}, {}
    for path in sorted((folder / "picks" / league / "results").glob("*.csv")):
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):               # a corrected row comes later and counts
                results[r["game"], r["id"]] = r
    for path in (folder / "picks" / league / "days").glob("*.json"):
        ranks |= {(r["game"], r["id"]): r["rank"] for r in _json(path)["rows"]}
    path = folder / "openers" / league / "top.json"
    if path.exists():
        top = {(b[0], str(b[1]), b[2]): i for d in _json(path).values() for i, b in enumerate(d["bets"], 1)}
    return results, ranks, top


def _refs(db, league):
    """{ESPN id: (ref, start, home, away)} of the games in the odds database. A game listed twice counts once, with the most prices."""
    if db is None:
        return {}
    return {r[0]: tuple(r[1:5]) for r in db.execute("""SELECT e.espn_id, r.id, e.start_at, e.home, e.away FROM event_ref r JOIN event e ON e.id = r.event_id
        WHERE e.league = ? ORDER BY (SELECT count(*) FROM selection s WHERE s.event_ref_id = r.id)""", (league,))}


def _boards(db, home, league):
    """{ESPN id: file} of the games whose pick'em lines are saved (oddsdb/aside.py)."""
    if db is None or league not in pickem.APPS:
        return {}
    folder = aside.folder(home, pickem.APPS[league][0], league)
    return {espn: folder / f"{ref}.jsonl" for espn, ref in db.execute("SELECT e.espn_id, r.ref FROM event_ref r JOIN event e ON e.id = r.event_id WHERE e.league = ?", (league,)) if (folder / f"{ref}.jsonl").exists()}


class League:
    """One league's saved files, and each game's rows when they are asked for."""

    def __init__(self, league, home, db, now, synced=True):
        self.league, self.home, self.db, self.now, self.synced, self.folder = league, home, db, now, synced, home / "tracker"
        self.known = _known(self.folder, league)
        self.opener, self.picks, self.prices = (_pages(self.folder / name, league, pattern) for name, pattern in (("openers", "games/*.json"), ("picks", "*-wk*/*.json"), ("price-run", "*/*.json")))
        self.refs, self.boards = _refs(db, league), _boards(db, home, league)
        self.starts = {espn: self.refs[espn][1] if espn in self.refs else utc((self.opener.get(espn) or self.picks.get(espn) or self.prices[espn])["kickoff"]).timestamp()
                       for espn in {*self.opener, *self.picks, *self.prices, *self.refs}}

    def final(self, espn):
        """Where a game's rows are kept for good."""
        return self.folder / "rows" / self.league / f"{espn}.json"

    def over(self, espn, found):
        """Whether nothing about a game can change any more. One without all its results, such as a postponed game, is made again each time."""
        opener = self.opener.get(espn)
        return self.synced and self.now - self.starts[espn] > SETTLED and all(p["result"] for p in found["picks"]) and (not opener or bool(opener.get("graded")))

    def pickem(self, espn):
        """(the pick'em lines of a game, {name as any book writes it: ESPN id}), or None."""
        if espn not in self.boards or espn not in self.opener:
            return None
        names = self.db.execute("SELECT n.name, p.espn_id FROM player_ref n JOIN player p ON p.id = n.player_id WHERE n.event_ref_id = ? AND p.espn_id IS NOT NULL", (self.refs[espn][0],))
        return aside.first_last(aside.read(self.boards[espn]), self.starts[espn]), {normalize(n): str(i) for n, i in names}

    def game(self, espn):
        """A game's rows, read back once they are final."""
        start, ref, kept = self.starts[espn], self.refs.get(espn), self.final(espn)
        if kept.exists():
            return _json(kept)
        opener, picks = self.opener.get(espn), self.picks.get(espn)
        name = lambda side: next((p[side] if isinstance(p[side], str) else p[side]["abbr"] for p in (picks, opener) if p), ref[2 if side == "home" else 3] if ref else "?")
        found = rows.game(self.league, espn, iso(datetime.fromtimestamp(start, timezone.utc)), name("home"), name("away"),
                          rows.first_last(rows._saved(self.db, self.home, ref[0], start)) if ref else None, opener, picks, self.prices.get(espn), *self.known, self.pickem(espn))
        if self.over(espn, found):
            sync.write(kept, json.dumps(found, separators=(",", ":"), ensure_ascii=False).encode())
        return found


def put(path, data):
    """Writes over the file instead of replacing it, so Google Drive keeps it as the same file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "r+b" if path.exists() else "wb") as f:
        f.write(data)
        f.truncate()


def week(day):
    d = date.fromisoformat(day)
    return (d - timedelta(days=(d.weekday() - 1) % 7)).isoformat()


def make(home, out, now, synced=True, leagues=("nba", "nfl")):
    """Writes the files that could have changed. Returns their paths. `synced` is whether our copy of the repo's files is up to date. Only one file's games are in memory at a time."""
    path, made, today = home / "odds.db", [], datetime.fromtimestamp(now, EASTERN).date()
    db = odds.connect(path, create=False) if path.exists() else None
    try:
        for league in leagues:
            have, groups, name = League(league, home, db, now, synced), {}, league.upper()
            for espn, start in sorted(have.starts.items(), key=lambda x: (x[1], x[0])):
                day = datetime.fromtimestamp(start, EASTERN).date().isoformat()
                for file, build in ((out / f"{name} sim edges {day[:7]}.xlsx", files.edges), (out / f"{name} all props, week of {week(day)}.xlsx", files.props), (out / "csv" / f"{name} all props {day[:7]}.csv", files.season_csv)):
                    groups.setdefault((file, build), []).append(espn)
                if espn in have.boards and espn in have.opener:
                    groups.setdefault((out / f"{name} openers vs {pickem.APPS[league][1]} {day[:7]}.xlsx", pickem.compare), []).append(espn)
            for (file, build), games in groups.items():
                kept = [have.final(g) for g in games]
                if file.exists() and all(k.exists() and k.stat().st_mtime <= file.stat().st_mtime for k in kept):
                    continue
                found = [g for g in map(have.game, games) if (any("pickem" in r for r in g["props"]) if build is pickem.compare else g["picks" if build is files.edges else "props"])]
                if found:
                    put(file, build(league, found, today))
                    made.append(file)
    finally:
        if db:
            db.close()
    return made


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m sheets.run", description=__doc__)
    p.add_argument("--home", type=Path, default=odds.DEFAULT)
    p.add_argument("--out", type=Path, help="folder for the files, default HOME/../sheets")
    p.add_argument("--once", action="store_true")
    a = p.parse_args(argv)
    while True:
        failed = False
        changed, errors = sync.sync(a.home / "tracker")
        try:
            made = make(a.home, a.out or a.home.parent / "sheets", time.time(), not errors)
        except Exception as e:                    # the next round may well work
            made, failed = [], True
            errors.append(f"sheets: {type(e).__name__} {e}")
        days = {}
        try:
            days = extract.daily(a.home)          # the finished days' prices as plain files, for research
        except Exception as e:
            failed = True
            errors.append(f"extract: {type(e).__name__} {e}")
        print(json.dumps({"at": iso(datetime.now(timezone.utc)), "changed": changed, "files": len(made), "days": days, "errors": errors[:10]}), flush=True)
        if a.once:
            return int(failed or bool(errors))
        time.sleep(EVERY)


if __name__ == "__main__":
    sys.exit(main())
