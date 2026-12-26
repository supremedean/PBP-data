"""The odds math in one place. Conversions, margin removal and expected value come from firsttd/market.py, which already had them tested.

    python -m oddsdb.probability      compares the ways of removing the margin on the site's own finished NBA props

A book's chance is an opinion with a margin, not the truth. Everything here says what the prices imply, nothing more.
"""
import json
from pathlib import Path

import numpy as np

from firsttd.market import METHODS, closing_value, decimal, devig, fair, from_decimal, implied, value  # noqa: F401  (this is where others import them from)
from sim.calibrate.distribution import logit, over, sigmoid

from .db import OPEN

PAIR = {"over": "under", "under": "over", "home": "away", "away": "home", "yes": "no", "no": "yes"}


def hold(prices):
    """The book's margin: the share of evenly spread money it keeps."""
    return 1 - 1 / sum(implied(p) for p in prices)


def no_vig(price, other, method="multiplicative"):
    """The chance of the first side with the margin removed. When a push is possible it is the chance given that there is no push."""
    return float(devig([implied(price), implied(other)], method=method)[0])


def pairs(board):
    """Rows of db.board that may be compared: both sides of one bet, at one book and one line, open at the same good look.

    Yields (row, other). Three-way markets and prices whose looks differ are left out, because the margin can't be read from them.
    """
    index = {}
    for r in board:
        if r["status"] == OPEN and r["price"] is not None and r["checked_at"] is not None:
            line = None if r["line"] is None else -r["line"] if r["market"] == "SPREAD" and r["side"] == "away" else r["line"]
            index[r["source"], r["source_event"], r["book"], r["raw_market"], r["source_player"], r["team"], line, r["side"]] = r
    for key, r in index.items():
        other = index.get((*key[:-1], PAIR.get(r["side"])))
        if r["side"] in ("over", "home", "yes") and r["market"] != "ML3" and other and other["checked_at"] == r["checked_at"]:
            yield r, other


def fair_board(board, method="multiplicative"):
    """[{book, market, period, player, team, side, line, chance, hold, checked_at}] for every bet with both sides priced."""
    return [{"book": a["book"], "market": a["market"], "period": a["period"], "player_id": a.get("player_id"), "source_player": a["source_player"], "team": a["team"],
             "side": a["side"], "line": a["line"], "chance": no_vig(a["price"], b["price"], method), "hold": hold([a["price"], b["price"]]), "checked_at": a["checked_at"]}
            for a, b in pairs(board)]


def consensus(chances, weights=None):
    """One chance from several books at the SAME line, averaged in log odds. {book: chance}; weights default to equal."""
    if not chances:
        return None
    w = np.array([1.0 if weights is None else weights.get(b, 0.0) for b in chances])
    return float(sigmoid(w @ logit(np.array(list(chances.values()))) / w.sum())) if w.sum() > 0 else None


def expected_value(price, chance, push=0.0):
    """Profit per $1 staked. `chance` leaves pushes out; `push` is how often the stake comes back."""
    return value(price, chance * (1 - push), push)


def one_sided(price, main):
    """A fair chance for a price with no other side ("20 or more"), taking its margin from the same book's main line for that player.

    ASSUMPTION: the margin works as a power of the chance and is the same all along the ladder. Books often take more on longshots, so the
    far ends still lean high.
    """
    from scipy.optimize import brentq
    q = [implied(p) for p in main]
    if sum(q) <= 1:
        return implied(price)
    k = brentq(lambda k: q[0] ** k + q[1] ** k - 1, 1.0, 64.0)
    return implied(price) ** k


def distribution(points, weights=None):
    """A whole-number distribution that fits a player's lines, as (low, probs) like sim/calibrate/distribution.py, and how badly it misses.

    points: [(line, chance of over)]. A negative binomial for spread-out stats, sliding to a binomial-like shape for tight ones, by least squares
    in log odds. Needs at least three different lines: two numbers can't be learned from one, so fewer gives None.
    """
    from scipy.optimize import minimize
    from scipy.stats import nbinom
    points = sorted((float(x), float(p)) for x, p in points if 0 < p < 1)
    if len({x for x, _ in points}) < 3:
        return None
    lines, goal = np.array([x for x, _ in points]), logit(np.array([p for _, p in points]))
    w = np.ones(len(points)) if weights is None else np.asarray(weights, float)
    top = int(max(20, lines.max() * 4))
    start = max(.3, float(np.interp(.5, [p for _, p in points][::-1], lines[::-1])))

    def shape(v):
        mean, size = np.exp(np.clip(v[0], -4, 7)), np.exp(np.clip(v[1], -3, 9))
        p = nbinom.pmf(np.arange(top + 1), size, size / (size + mean))
        return p / p.sum()

    def miss(v):
        probs = shape(v)
        got = np.array([over(0, probs, x) or 1e-9 for x in lines])
        return float(w @ (logit(got) - goal) ** 2 / w.sum())
    best = min((minimize(miss, [np.log(start), s], method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-8, "maxiter": 600}) for s in (0.0, 2.5)), key=lambda r: r.fun)
    return 0, shape(best.x), float(np.sqrt(best.fun))


# ---- which way of removing the margin fits best

COMBOS = {"PRA": ("PTS", "REB", "AST"), "P+R": ("PTS", "REB"), "P+A": ("PTS", "AST"), "R+A": ("REB", "AST"), "S+B": ("STL", "BLK")}


def finished(root=Path(__file__).resolve().parents[1]):
    """[(game, stat, price over, price under, 1 if over)] for finished NBA props whose player has a box score. Pushes and absences are left out."""
    out = []
    for file in sorted((root / "data" / "lines").glob("*.json")):
        lines = json.loads(file.read_text(encoding="utf-8"))
        history = json.loads((root / "data" / "history" / file.name).read_text(encoding="utf-8"))["teamLines"]
        for game, people in lines.items():
            box = {n: s for team in history.get(game, {}).values() for n, s in team.items()}
            for name, props in people.items():
                for stat, (line, a, b) in props.items():
                    s = box.get(name)
                    got = None if s is None else sum(s[x] for x in COMBOS[stat]) if stat in COMBOS and all(x in s for x in COMBOS[stat]) else s.get(stat)
                    if got is not None and got != line and a and b and abs(a) >= 100 and abs(b) >= 100:
                        out.append((game, stat, a, b, int(got > line)))
    return out


def compare(rows, seed=0, times=500):
    """Log loss of each method, and its gap to multiplicative with a 95% range that treats a game as one piece of evidence."""
    y, games = np.array([r[4] for r in rows]), np.array([r[0] for r in rows])
    loss = {}
    for m in METHODS:
        p = np.array([no_vig(a, b, m) for _, _, a, b, _ in rows])
        loss[m] = -(y * np.log(p) + (1 - y) * np.log(1 - p))
    names, at = np.unique(games, return_inverse=True)
    count, rng, out = np.bincount(at), np.random.default_rng(seed), {}
    pick = rng.integers(0, len(names), (times, len(names)))
    for m in METHODS:
        gap = np.bincount(at, loss[m] - loss["multiplicative"])
        boot = gap[pick].sum(1) / count[pick].sum(1)
        out[m] = {"loss": float(loss[m].mean()), "gap": float(gap.sum() / count.sum()), "range": [float(x) for x in np.percentile(boot, [2.5, 97.5])]}
    return {"props": len(rows), "games": len(names), "methods": out}


if __name__ == "__main__":
    rows = finished()
    for label, part in (("all", rows), ("lopsided, one side past -200", [r for r in rows if min(r[2], r[3]) < -200])):
        print(label, json.dumps(compare(part), indent=1) if part else "none")
    print("over came in", round(np.mean([r[4] for r in rows]), 4), "fair chance of over", round(np.mean([no_vig(r[2], r[3]) for r in rows]), 4))
