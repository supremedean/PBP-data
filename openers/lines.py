"""One line of ours and what the books did with it: their first line, their last one, and one bet at the open.

A row is one market or one player's stat:

    line, over    our line and our chance of the over there. SPREAD is the home team's line and "over" means the home team covers.
                  ML has no line, and "over" is the home team's chance to win
    ladder        [[line, our chance of going over it], ...] at half points, to read our chance at a book's line
    books         {book: {"open": READ, "close": READ, "early": true}}. `early` means it was up before ours was saved
    open, close   READ over all books: the first look at which any had it, and the last before kickoff
    bet           [book, side, line, price, our chance, expected profit per dollar, read at, edge, corrected chance,
                  corrected edge] or null. The edge is our chance minus the one the price implies, as on the rest of the site

READ is [read at, line, the books' fair chance of the over, our chance of the over at that line]. A book's ends with its American prices for the over and
the under, except those saved in the job's first hour (2026-12-27); the one over all books ends with how many there were. Chances have the book's cut removed.

Past edges were about three times too big. The corrected chance sits between the book's fair chance and ours, at `trust` of the way in log odds.
trust.json has the share for each league and kind of line that passed a test on unseen games (nba/REPORTS.md, sim/REPORTS.md); others have no corrected chance.
"""
import json
import math
from pathlib import Path

from oddsdb.probability import expected_value, implied, no_vig
from pricerun.combine import Board, average, odds
from sim.calibrate.distribution import logit, sigmoid

GAME = ("SPREAD", "TOTAL", "ML")
TRUST = json.loads((Path(__file__).parent / "trust.json").read_text(encoding="utf-8"))


def rung(ladder, line):
    """Our chance of going over a half point, between two rungs if it falls there. None outside the ladder."""
    if not ladder or not ladder[0][0] <= line <= ladder[-1][0]:
        return None
    low = max((x for x in ladder if x[0] <= line), key=lambda x: x[0])
    high = min((x for x in ladder if x[0] >= line), key=lambda x: x[0])
    if low[0] == high[0]:
        return low[1]
    t = (line - low[0]) / (high[0] - low[0])
    a, b = (float(logit(min(max(p, 1e-4), 1 - 1e-4))) for p in (low[1], high[1]))
    return float(sigmoid(a + t * (b - a)))


def ours_at(row, line):
    """(our chance of the over given no push, chance of a push) at a book's line, or None when our ladder doesn't reach it."""
    if line is None:
        return (row["over"], 0.0)
    if line != math.floor(line):
        p = rung(row["ladder"], line)
        return None if p is None else (p, 0.0)
    a, b = rung(row["ladder"], line - .5), rung(row["ladder"], line + .5)
    if a is None or b is None:
        return None
    win, lose = min(a, b), 1 - max(a, b)
    return (win / (win + lose), 1 - win - lose) if win + lose > 0 else None


def usable(rows, stat):
    """The books' two-sided prices: [(book, line, over, under)]. The moneyline has no line."""
    return [(b, None if stat == "ML" else float(line), over, under) for b, line, over, under in rows if odds(over) and odds(under) and (stat == "ML" or line is not None)]


def together(rows, stat, shape):
    """(line, fair chance, books) over all books, or None. Books at another line count only when the stat has a shape to move them with."""
    if not rows:
        return None
    if stat == "ML":
        return None, average({b: no_vig(o, u) for b, _, o, u in rows}), len(rows)
    board = Board(rows, shape)
    line = board.line()
    found = board.at(line)
    return line, average(found), len(found)


def corrected(fair, ours, trust):
    a, b = (float(logit(min(max(p, .005), .995))) for p in (fair, ours))
    return float(sigmoid(a + trust * (b - a)))


def bet(row, rows, at, trust=None):
    """The best bet by our numbers among the books that opened first, or None when none has an expected gain."""
    best = None
    for b, line, over, under in rows:
        mine = ours_at(row, line)
        if not mine:
            continue
        p, push = mine
        for side, chance, price in (("over", p, over), ("under", 1 - p, under)):
            gain = expected_value(price, chance, push)          # which takes the pushes out itself
            if gain > 0 and (best is None or gain > best[5]):
                best = [b, side, line, price, round(chance, 4), round(gain, 4), at, round(chance - implied(price), 4), None, None]
                if trust is not None:
                    fair = no_vig(over, under)
                    less = corrected(fair if side == "over" else 1 - fair, chance, trust)
                    best[8:] = [round(less, 4), round(less - implied(price), 4)]
    return best


def look(row, stat, rows, at, ours_at_time, shape=None, last=True, trust=None):
    """Adds one look at the books to a row. `last` False leaves the closing numbers as they are, so quiet hours don't fill the branch.

    Returns True when something was written."""
    rows = usable(rows, stat)
    if not rows:
        return False
    read = lambda line, fair: [at, line, round(fair, 4), None if (mine := ours_at(row, line)) is None else round(mine[0], 4)]
    changed, books, early = False, row.setdefault("books", {}), at <= ours_at_time
    first = not books
    for b, line, over, under in rows:
        now = [*read(line, no_vig(over, under)), over, under]
        if b not in books:
            books[b] = {"open": now, "close": now, **({"early": True} if early else {})}
            changed = True
        elif last and books[b]["close"][0] != at:
            books[b]["close"] = now
            changed = True
    line, fair, n = together(rows, stat, shape)
    if first:
        row["open"], row["bet"] = [*read(line, fair), n], None if early else bet(row, rows, at, trust)
    if first or last:
        row["close"] = [*read(line, fair), n]
    return changed


def over_by(stat, actual, line):
    """How far the result went over the line. Zero is a push."""
    return actual + line if stat == "SPREAD" else actual if stat == "ML" else actual - line


def won(stat, actual, line, side):
    """1, 0, or None for a push."""
    d = over_by(stat, actual, line)
    return None if d == 0 else int((d > 0) == (side == "over"))
