"""Player ratings and match win chances.

Two Elo ratings per player, one for all matches and one per surface, updated after every match. The chance to win is a
small logistic formula on the rating gaps and the ranking gap at the time. Nothing after a match is used for its chance.
"""
import bisect
import json
import math
from pathlib import Path

from .surfaces import surface

PARAMS = Path(__file__).parent / "params.json"
START, UNRANKED = 1500.0, 200  # ESPN lists about 100 to 150 players, so anyone else counts as 200th
SHIFT = 5
K_ALL, K_SURFACE, DROP = 200.0, 350.0, 0.3  # chosen on 2023 and 2024, see REPORTS.md


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


class Ratings:
    def __init__(self, k_all=K_ALL, k_surface=K_SURFACE, drop=DROP):
        self.k = {"All": k_all, "Hard": k_surface, "Clay": k_surface, "Grass": k_surface}
        self.drop, self.rating, self.played = drop, {}, {}

    def get(self, pid, kind):
        return self.rating.get((pid, kind), START)

    def on_surface(self, pid, court):
        """A surface rating means little after a few matches, so it leans on the overall one until about ten."""
        n, base = self.played.get((pid, court), 0), self.get(pid, "All")
        if not court:
            return base
        return (n * self.get(pid, court) + 10 * base) / (n + 10)

    def update(self, winner, loser, court):
        for kind in ("All", court) if court else ("All",):
            w, l = self.get(winner, kind), self.get(loser, kind)
            miss = 1 - 1 / (1 + 10 ** ((l - w) / 400))
            for pid, r, sign in ((winner, w, 1), (loser, l, -1)):
                n = self.played.get((pid, kind), 0)
                self.rating[pid, kind] = r + sign * self.k[kind] / (n + SHIFT) ** self.drop * miss
                self.played[pid, kind] = n + 1


class Ranks:
    """The ranking in force at a moment. A ranking counts from the moment ESPN stamped it."""

    def __init__(self, rankings):
        self.lists = {t: ([d for d, _ in v], [r for _, r in v]) for t, v in rankings.items()}

    def at(self, tour, when):
        days, lists = self.lists[tour]
        i = bisect.bisect_right(days, when) - 1
        return lists[i] if i >= 0 else {}


def gaps(all_gap, surface_gap, rank_a, rank_b):
    """The formula's inputs, from player A's side. All are zero for two equal players."""
    return [all_gap / 400, surface_gap / 400, math.log((rank_b or UNRANKED) / (rank_a or UNRANKED))]


def chance(params, x, best=3):
    """The chance that player A wins. Five sets give the better player more time to show it."""
    return sigmoid(sum(w * v for w, v in zip(params["weights"], x)) * (params["five"] if best == 5 else 1))


def first_set(p, share):
    """The chance to take the first set. One set is closer to a coin flip than a match, by a share fitted on past matches."""
    return sigmoid(share * math.log(p / (1 - p)))


def walk(matches, ranks, **tuning):
    """Go through the matches in order. Yields each with its inputs as they stood before it, then learns from it."""
    book = Ratings(**tuning)
    rows = []
    for m in matches:
        a, b = m["people"]
        court = surface(m["event"])
        table = ranks.at(m["tour"], m["date"])
        ra, rb = (table.get(p["id"], [None])[0] for p in (a, b))
        x = gaps(book.get(a["id"], "All") - book.get(b["id"], "All"), book.on_surface(a["id"], court) - book.on_surface(b["id"], court), ra, rb)
        rows.append({"m": m, "court": court, "ranks": (ra, rb), "x": x, "seen": min(book.played.get((p["id"], "All"), 0) for p in (a, b)), "won": a["won"]})
        book.update(*((a["id"], b["id"]) if a["won"] else (b["id"], a["id"])), court)
    return rows, book


def fit(rows, keep=range(3)):
    """Logistic regression without an intercept, because swapping the players must flip the chance."""
    import numpy as np
    x, y = np.array([r["x"] for r in rows]), np.array([r["won"] for r in rows], float)
    keep, w = list(keep), np.zeros(3)
    for _ in range(25):
        p = 1 / (1 + np.exp(-x @ w))
        g = x[:, keep].T @ (y - p) - 0.5 * w[keep]
        h = (x[:, keep] * (p * (1 - p))[:, None]).T @ x[:, keep] + 0.5 * np.eye(len(keep))
        w[keep] += np.linalg.solve(h, g)
    return [round(float(v), 4) for v in w]


def stretch(z, y):
    """The one number that, multiplied into the log odds z, fits the outcomes y best."""
    import numpy as np
    k = 1.0
    for _ in range(25):
        p = 1 / (1 + np.exp(-k * z))
        k += float(np.sum(z * (y - p)) / np.sum(z * z * p * (1 - p)))
    return round(k, 4)


def load():
    return json.loads(PARAMS.read_text())
