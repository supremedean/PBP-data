"""What a bet was worth at the close: every book's last prices against the price we took. README.md, "Closing value", has the rules.

    python -m oddsdb.closing BETS [--home DIR]     scores a list of bets on the prices saved on the Mac, minute by minute

`close` takes prices in the shape of the `prices` branch, so the same rules score a bet on GitHub and here. They were fixed on 2026-12-27, before
any bet was scored with them. A change needs a new RULES number, and bets scored under different numbers are never added together.
"""
import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from pricerun.combine import SHAPES, YES, Board, average, odds, solve, split
from sim.ingest.ids import normalize
from sim.timeutil import iso, utc

from . import db as saved
from .probability import expected_value

RULES = 1
BOOKS = 3                 # with fewer, one book's odd price would decide
FRESH = 45 * 60           # seconds before the start. Prices read earlier than this aren't a close
GAME = ("SPREAD", "TOTAL", "ML")
PRICES = """SELECT b.key AS book, s.id, s.side, t.line, t.price, t.status, t.seen_at
    FROM selection s JOIN raw_market w ON w.id = s.raw_market_id JOIN market m ON m.id = w.market_id JOIN book b ON b.id = s.book_id
    JOIN player_ref n ON n.id = s.player_ref_id JOIN player p ON p.id = n.player_id
    JOIN tick t ON t.selection_id = s.id AND t.seen_at = (SELECT max(seen_at) FROM tick WHERE selection_id = s.id AND seen_at < ?)
    WHERE s.event_ref_id = ? AND (p.espn_id = ? OR p.espn_id IS NULL AND p.folded = ?) AND m.key = ? AND w.period = 'game' AND w.alternate = 0 AND s.side IN ('over', 'under')"""


def close(league, stat, rows, line, side, price, read_at, kickoff):
    """One player prop bet at the close.

    rows: [[book, line, over price, under price]], read at `read_at`. line, side, price: the bet. Times are ISO text or Unix seconds.
    Returns rules, at, early (seconds before the start), chance (fair chance of our side at our line if it isn't a push), push (how often it is one),
    gain (expected profit per dollar at our price), books, same (books at our line), moved (fewer than BOOKS of them are), ok and why.
    chance, push and gain are null when `why` says they can't be known. A bet counts in a total only when ok is true.
    """
    if side not in ("over", "under") or not odds(price) or line is None:
        raise ValueError(f"not a bet on a player's line: {side!r} {line!r} at {price!r}")
    at, start = (x if isinstance(x, (int, float)) else utc(x).timestamp() for x in (read_at, kickoff))
    shape, line = SHAPES[league].get(stat), float(line)
    board = Board([] if stat in YES or stat in GAME else rows, shape)
    found = board.at(line)
    same = sum(own == line for own, _ in board.fair.values())
    out = {"rules": RULES, "at": iso_of(at), "early": round(start - at), "chance": None, "push": None, "gain": None, "books": len(found), "same": same, "moved": same < BOOKS, "ok": False, "why": None}
    whole = line == math.floor(line)
    if stat in YES or stat in GAME:
        out["why"] = "market"
    elif at >= start:
        out["why"] = "started"                  # a price from a running game knows part of the result
    elif not found:
        out["why"] = "no prices"
    elif whole and not shape:
        out["why"] = "push"                     # no way to say how often the stake comes back
    if out["why"]:
        return out
    over = average(found)
    push = split(solve(line, over, shape), shape, line)[1] if whole else 0.0
    chance = over if side == "over" else 1 - over
    out.update(chance=round(chance, 4), push=round(push, 4), gain=round(expected_value(price, chance, push), 4))
    out["why"] = "early" if start - at > FRESH else "few books" if len(found) < BOOKS else None
    out["ok"] = out["why"] is None
    return out


def iso_of(at):
    return iso(datetime.fromtimestamp(at, timezone.utc))


def last_prices(db, ref, start, player, stat, name=None):
    """([[book, line, over price, under price]], read at) as they stood just before the start, or ([], None) without a good look.

    Some players were saved before their ESPN id was known, so `name` finds those. Only books still offering both sides at one line count: an offer taken down before the start is no longer a price.
    """
    looked = db.execute("SELECT max(at) FROM poll WHERE event_ref_id = ? AND ok = 1 AND at < ?", (ref, start)).fetchone()[0]
    if looked is None:
        return [], None
    offers = {}
    for r in db.execute(PRICES, (start, ref, player, normalize(name or ""), stat)):
        if r["status"] == saved.OPEN and r["price"] is not None and r["line"] is not None:
            offers.setdefault(r["book"], {}).setdefault(r["line"] / 100, {})[r["side"]] = r["price"]
    return [[b, line, o["over"], o["under"]] for b, lines in sorted(offers.items()) for line, o in lines.items() if len(lines) == 1 and len(o) == 2], looked


def score(db, bet):
    """`close` for one bet from the saved prices. bet: league, game and player (ESPN ids), stat, side, line, price, and `name` if known."""
    row = db.execute("""SELECT r.id, e.start_at FROM event_ref r JOIN event e ON e.id = r.event_id WHERE e.league = ? AND e.espn_id = ?
        ORDER BY (SELECT count(*) FROM selection s WHERE s.event_ref_id = r.id) DESC""", (bet["league"], str(bet["game"]))).fetchone()
    rows, at = last_prices(db, row[0], row[1], str(bet["player"]), bet["stat"], bet.get("name")) if row else ([], None)
    if at is None:
        return None
    return close(bet["league"], bet["stat"], rows, bet["line"], bet["side"], bet["price"], at, row[1])


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m oddsdb.closing", description=__doc__.splitlines()[0])
    p.add_argument("bets", type=Path, help="one bet a line, as JSON: league, game, player, stat, side, line, price, and name if known")
    p.add_argument("--home", type=Path, default=saved.DEFAULT)
    a = p.parse_args(argv)
    db = saved.connect(a.home / "odds.db", create=False)
    for text in a.bets.read_text(encoding="utf-8").splitlines():
        bet = json.loads(text)
        print(json.dumps({**bet, "closing": score(db, bet)}))


if __name__ == "__main__":
    sys.exit(main())
