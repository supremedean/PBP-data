"""One folder of plain files for each finished day, so research can read a day's prices without opening the database.

    python -m oddsdb.extract [--home DIR] [--out DIR]

    home/extract/<Eastern date of the games>/ticks.parquet   every change of every book's main full game lines, for that day's games
    home/extract/<Eastern date of the games>/polls.parquet   every look at those games, and every look that failed meanwhile

A price holds until the next row of its `selection`, but is only known to have held until the last good look in polls. Times are Unix seconds, UTC.
These files hold prices, so they stay on this computer and out of the repo, like the database.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import polars as pl

from sim.timeutil import EASTERN

from . import db as odds

STARTED = 3600             # seconds after the day's last start before its files are made
BACK = 14                  # days looked back for one that was missed
TICKS = """SELECT t.seen_at, t.updated_at, r.league, e.espn_id AS game, e.away, e.home, e.start_at, b.key AS book, m.key AS market, coalesce(p.name, n.name) AS player,
    p.espn_id AS player_espn_id, s.team, s.side, t.line / 100.0 AS line, t.price, CASE t.status WHEN 0 THEN 'open' ELSE 'gone' END AS status, t.live, s.id AS selection
    FROM selection s JOIN tick t ON t.selection_id = s.id JOIN book b ON b.id = s.book_id JOIN raw_market w ON w.id = s.raw_market_id JOIN market m ON m.id = w.market_id
    JOIN event_ref r ON r.id = s.event_ref_id JOIN event e ON e.id = r.event_id LEFT JOIN player_ref n ON n.id = s.player_ref_id LEFT JOIN player p ON p.id = n.player_id
    WHERE s.event_ref_id = ? AND w.alternate = 0 AND w.period = 'game' ORDER BY t.seen_at, s.id"""
POLLS = """SELECT p.at, r.league, e.espn_id AS game, p.ok, p.rows, p.changed, p.gone, p.error, a.books FROM poll p LEFT JOIN event_ref r ON r.id = p.event_ref_id
    LEFT JOIN event e ON e.id = r.event_id LEFT JOIN ask a ON a.id = p.ask_id WHERE """
I, S, F = pl.Int64, pl.String, pl.Float64
TICK_TYPES = dict(seen_at=I, updated_at=I, league=S, game=S, away=S, home=S, start_at=I, book=S, market=S, player=S, player_espn_id=S, team=S, side=S, line=F, price=I, status=S, live=I, selection=I)
POLL_TYPES = dict(at=I, league=S, game=S, ok=I, rows=I, changed=I, gone=I, error=S, books=S)


def days(db, now, back=BACK):
    """{Eastern date: [event_ref ids]} of the days whose games have all started an hour ago or more."""
    found = {}
    for ref, start in db.execute("SELECT r.id, e.start_at FROM event_ref r JOIN event e ON e.id = r.event_id WHERE e.start_at > ? ORDER BY e.start_at, r.id", (now - back * 86400,)):
        found.setdefault(datetime.fromtimestamp(start, EASTERN).date().isoformat(), []).append((ref, start))
    return {day: [r for r, _ in games] for day, games in found.items() if max(s for _, s in games) + STARTED <= now}


def _put(path, rows, types):
    part = path.with_name(f".{path.name}.part")
    pl.DataFrame([tuple(r) for r in rows], schema=types, orient="row").write_parquet(part, compression="zstd")
    os.replace(part, path)
    return len(rows)


def write(db, refs, folder):
    """Writes one day's two files. The ticks go last, so a folder with ticks.parquet is whole."""
    folder.mkdir(parents=True, exist_ok=True)
    marks = ",".join("?" * len(refs))
    polls = db.execute(POLLS + f"p.event_ref_id IN ({marks})", refs).fetchall()
    if polls:
        polls += db.execute(POLLS + "p.event_ref_id IS NULL AND p.at BETWEEN ? AND ?", (min(p[0] for p in polls), max(p[0] for p in polls))).fetchall()
    count = _put(folder / "polls.parquet", sorted(polls, key=lambda p: p[0]), POLL_TYPES)
    return {"polls": count, "ticks": _put(folder / "ticks.parquet", [t for r in refs for t in db.execute(TICKS, (r,))], TICK_TYPES)}


def daily(home, now=None, out=None):
    """Makes the files of every day that is over and has none. Returns {date: {"polls", "ticks"}}."""
    home, now = Path(home), time.time() if now is None else now
    out, made = Path(out) if out else home / "extract", {}
    if not (home / "odds.db").exists():
        return made
    db = odds.connect(home / "odds.db", create=False)
    try:
        for day, refs in days(db, now).items():
            if not (out / day / "ticks.parquet").exists() and db.execute(f"SELECT 1 FROM selection s JOIN tick t ON t.selection_id = s.id WHERE s.event_ref_id IN ({','.join('?' * len(refs))}) LIMIT 1", refs).fetchone():
                made[day] = write(db, refs, out / day)
    finally:
        db.close()
    return made


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m oddsdb.extract", description=__doc__.splitlines()[0])
    p.add_argument("--home", type=Path, default=odds.DEFAULT)
    p.add_argument("--out", type=Path, help="default HOME/extract")
    print(json.dumps(daily((a := p.parse_args(argv)).home, out=a.out)))


if __name__ == "__main__":
    sys.exit(main())
