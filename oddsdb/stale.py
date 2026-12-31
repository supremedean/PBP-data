"""Which book hasn't moved yet: a price still where it was at the last read, while most of the others have moved.

Tested before it was built (31 December 2026), on the saved history's NBA player props. The rule was fixed on 26 to 28 December and run on 29 and
30. The test script had a fault (a line a book had moved off still counted), found and corrected after those two nights were opened; the rule did
not change. Corrected, 29 and 30 December, 15 minutes back: a flagged book came at least halfway to the others by the tip 86% of the time, against
51% for books just as far apart whose others had not just moved. Betting its old price was worth +6% at its own closing price (-1% for the
others), before anything that could stop the bet.

It is mostly Bovada (121 of 159 flags), which reportedly does not take New York. BetMGM showed a little (+2%, 12 flags), BetRivers nothing (-2%,
12), and the other books had too few to say. It is what our feed shows, which is not proven to be the book itself. The NFL has too little history,
so only the NBA is flagged. Reading every 5 minutes catches fewer moves than 15 would.
"""
from datetime import datetime
from functools import lru_cache
from statistics import median

from pricerun import combine

LEAGUES = ("nba",)
APART = 0.04            # how far behind the others' middle chance a book must sit
MOVE = 0.03             # a move of this much chance counts
MOVERS = 3              # this many others, and more than half of them, moved the same way
BOOKS = 4               # books with both sides needed
SINCE = (240, 1020)     # the last read must be this many seconds old: the test looked 5 and 15 minutes back

_shape = {league: {stat: tuple(v) if isinstance(v, list) else v for stat, v in found.items()} for league, found in combine.SHAPES.items() if isinstance(found, dict)}
_solve = lru_cache(maxsize=None)(combine.solve)


def _seconds(at):
    return datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()


class _Board(combine.Board):
    def at(self, line, without=None):
        out = {}
        for book, (own, p) in self.fair.items():
            if own == line:
                out[book] = p
            else:
                if book not in self.means:
                    self.means[book] = _solve(own, p, self.shape)
                out[book] = min(max(combine.split(self.means[book], self.shape, line)[0], 1e-4), 1 - 1e-4)
        return out


def _stat(rows, before, held, shape, at, fresh):
    """[[book, side, since]] for one player's stat. `before` is its rows at the last read, `held` what was flagged then."""
    now = _Board(rows, shape)
    if len(now.fair) < BOOKS:
        return []
    ref = now.line()
    chance, old = now.at(ref), _Board(before, shape).at(ref)
    same = {r[0] for r in rows} & {r[0] for r in before if r in rows}       # its line and both prices unchanged
    was = {book: (side, since) for book, side, since in held}
    out = []
    for book in chance:
        others = [b for b in chance if b != book]
        if book not in same or len(others) < MOVERS:
            continue
        gap = median(chance[b] for b in others) - chance[book]             # above zero, its over is the cheap side
        if abs(gap) < APART:
            continue
        side = "over" if gap > 0 else "under"
        if was.get(book, (None,))[0] == side:                              # still waiting, so it stays flagged
            out.append([book, side, was[book][1]])
            continue
        if not fresh:
            continue
        moved = [chance[b] - old[b] for b in others if b in old]
        count = sum(m >= MOVE if gap > 0 else m <= -MOVE for m in moved)
        if count >= MOVERS and count > len(moved) / 2:
            out.append([book, side, at])
    return out


def flags(league, page, previous):
    """{player id: {market: [[book, side, since]]}} for one game's new file, given the file before it (or None)."""
    if league not in LEAGUES or not previous:
        return {}
    age = _seconds(page["at"]) - _seconds(previous["at"])
    if not 0 <= age <= SINCE[1]:
        return {}
    out = {}
    for who, stats in page["players"].items():
        for stat, rows in stats.items():
            shape, before = _shape[league].get(stat), previous["players"].get(who, {}).get(stat)
            if shape and before:
                found = _stat(rows, before, previous.get("stale", {}).get(who, {}).get(stat, []), shape, page["at"], age >= SINCE[0])
                if found:
                    out.setdefault(who, {})[stat] = found
    return out
