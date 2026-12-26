"""Turns every book's price on one prop into one fair number, and flags a book that is out of step.

Nothing from the simulators goes in here, and nothing here goes into them. A stat's result is taken to follow a negative binomial with
variance a * mean + b * mean^2; shapes.json holds a and b for each stat. The shape is only needed to compare books at different lines.
"""
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

import numpy as np

from oddsdb.probability import consensus, expected_value, no_vig
from sim.calibrate.distribution import logit

SHAPES = json.loads((Path(__file__).parent / "shapes.json").read_text(encoding="utf-8"))
YES = ("TD", "DOUBLE_DOUBLE", "FIRST_BASKET")      # mostly sold on one side only
TRIM = 5              # with this many books, the highest and the lowest are left out of the average
OTHERS = 3            # books needed besides the one being checked
GAIN = 0.03           # expected profit per dollar, against the other books, that flags a price
MOVED_GAIN = 0.06     # the same when the other books had to be moved to this book's line, which is less certain
SMALLEST, LARGEST = 0.01, 600.0
WIDTH = 900           # no stat gets near this


def odds(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) >= 100


def chances(mean, shape):
    """The chance of 0, 1, 2, ... for a stat with this mean."""
    a, b = shape
    spread = max(a * mean + b * mean ** 2, mean * 1.0001)      # never narrower than a Poisson
    size = mean ** 2 / (spread - mean)
    k = np.arange(1, WIDTH)
    steps = np.log((k - 1 + size) / k) + math.log(mean / (size + mean))
    return np.exp(np.r_[0.0, np.cumsum(steps)] - size * math.log1p(mean / size))


def split(mean, shape, line):
    """(chance of over given no push, chance of a push) at a line."""
    p = chances(mean, shape)
    under, over = p[:math.ceil(line)].sum(), p[math.floor(line) + 1:].sum()
    return float(over / (over + under)), float(max(0.0, 1 - over - under)) if line == math.floor(line) else 0.0


def solve(line, over, shape):
    """The mean at which the chance of over, given no push, is `over`."""
    low, high = math.log(SMALLEST), math.log(LARGEST)
    for _ in range(40):
        middle = (low + high) / 2
        low, high = (middle, high) if split(math.exp(middle), shape, line)[0] < over else (low, middle)
    return math.exp((low + high) / 2)


def average(found, trim=TRIM):
    """One chance from {book: chance}, in log odds, without the highest and lowest when there are at least `trim` books."""
    if len(found) >= trim:
        order = sorted(found, key=found.get)
        found = {b: found[b] for b in order[1:-1]}
    return consensus(found)


class Board:
    """The books' two-sided prices on one player's stat."""
    def __init__(self, rows, shape):
        self.shape = shape
        self.rows = [(b, float(line), over, under) for b, line, over, under in rows if line is not None and odds(over) and odds(under)]
        self.fair = {b: (line, no_vig(over, under)) for b, line, over, under in self.rows}
        self.means = {}

    def at(self, line, without=None):
        """{book: its chance of over at this line}. Books at another line are moved there, or left out when the stat has no shape."""
        out = {}
        for b, (own, p) in self.fair.items():
            if b == without:
                continue
            if own == line:
                out[b] = p
            elif self.shape:
                if b not in self.means:
                    self.means[b] = solve(own, p, self.shape)
                out[b] = min(max(split(self.means[b], self.shape, line)[0], 1e-4), 1 - 1e-4)
        return out

    def line(self):
        """The line most books use. A tie goes to the one nearest the middle of all of them."""
        count = Counter(line for line, _ in self.fair.values())
        middle = median(line for line, _ in self.fair.values())
        return min(count, key=lambda x: (-count[x], abs(x - middle), x))

    def flags(self):
        """[[book, side, line, chance by the other books, expected profit per dollar, whether others had to be moved]], biggest first."""
        out = []
        for b, line, over, under in self.rows:
            same = {x: p for x, (own, p) in self.fair.items() if x != b and own == line}
            moved = len(same) < OTHERS
            others = self.at(line, without=b) if moved else same
            if len(others) < OTHERS:
                continue
            p, push = average(others, OTHERS), 0.0        # trimmed, or one wild book would get the others flagged
            if line == math.floor(line):
                if not self.shape:
                    continue
                push = split(solve(line, p, self.shape), self.shape, line)[1]
            for side, chance, price in (("over", p, over), ("under", 1 - p, under)):
                gain = expected_value(price, chance * (1 - push), push)
                if gain >= (MOVED_GAIN if moved else GAIN):
                    out.append([b, side, line, round(chance, 4), round(gain, 4), moved])
        return sorted(out, key=lambda x: -x[4])


COLUMNS = ["player", "name", "stat", "line", "over", "mean", "books", "same", "apart", "flags"]


def prop(rows, shape):
    """{line, over, mean, books, same, apart, flags} for one prop, or None without a two-sided price.

    over: chance of over at `line` if it isn't a push. mean: what that implies, null for a stat without a shape. same: books at `line`.
    apart: how far the books are from each other, as a standard deviation in log odds.
    """
    board = Board(rows, shape)
    if not board.fair:
        return None
    line = board.line()
    found = board.at(line)
    over = average(found)
    return {"line": line, "over": round(over, 4), "mean": round(solve(line, over, shape), 3) if shape else None, "books": len(found),
            "same": sum(own == line for own, _ in board.fair.values()), "apart": round(float(np.std(logit(np.array(list(found.values()))))), 4) if len(found) > 1 else None, "flags": board.flags()}


def scorer(rows):
    """[chance with the books' cut still in, books, fair chance or null] of a yes. The fair one needs a book that prices both sides."""
    asked = {b: float(consensus({b: 100 / (100 + p) if p > 0 else -p / (100 - p)})) for b, _, p, _ in rows if odds(p)}
    both = {b: no_vig(p, q) for b, _, p, q in rows if odds(p) and odds(q)}
    return [round(average(asked), 4), len(asked), round(average(both), 4) if both else None] if asked else None


def game(league, prices, names):
    """Every prop in one game's price file: (rows in the order of COLUMNS, [[player, name, *scorer(), stat]])."""
    rows, yes = [], []
    for who, stats in prices["players"].items():
        name = names.get(who)
        for stat, books in stats.items():
            if stat in YES:
                if s := scorer(books):
                    yes.append([who, name, *s, stat])
            elif p := prop(books, SHAPES[league].get(stat)):
                rows.append([who, name, stat, *(p[c] for c in COLUMNS[3:])])
    return rows, yes


def chance(row, line, league):
    """The run's chance of over, given no push, at any line. None when the line differs and the stat has no shape."""
    r = dict(zip(COLUMNS, row))
    if line == r["line"]:
        return r["over"]
    shape = SHAPES[league].get(r["stat"])
    return split(r["mean"], shape, line)[0] if shape else None
