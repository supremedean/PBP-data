"""Tests the first basket and double-double chances on past games, against a simple guess and DraftKings' closing prices.

    python -m nba.specials 2027                    # as if both lineups were out, about 3 minutes
    python -m nba.specials 2027 --every 2 --likely # half the games, with the likely starters instead

ESPN has these prices from April 2026 on. Needs `python -m nba.ingest --seasons 2023 2027`.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context

import numpy as np

from . import double, feed, first, players
from .backtest import actual, named
from .engine import B
from .features import group
from .project import simulate

BATCH = 12
FLOORS = {"first": (.06, .08, .1, .12, .14, .17), "double": (.02, .05, .1, .2, .3, .4, .5, .6, .7, .8)}


def is_double(r):
    return sum(actual(r, s) >= 10 for s in ("PTS", "REB", "AST", "STL", "BLK")) >= 2


def games(season, likely=False):
    """[(game, sides, context), first basket chances, who made it, the simple guess of each player's double-doubles] with only what was known."""
    p, fit, out = players.params(), first.json.loads(first.PATH.read_text()), []
    done, by_group, waiting = {}, np.array([[5., 100.], [7., 100.], [21., 100.]]), []
    from .engine import Sim
    for game, sides, context, seen, history in first.walk(range(max(2023, season - 3), season + 1), season):
        while waiting and waiting[0][0] <= game["tip"]:
            for r in waiting.pop(0)[1]:
                hit = is_double(r)
                done.setdefault(r["player"], np.zeros(2))[:] += hit, 1
                by_group[group(r["pos"])] += hit, 1
        x = (game, sides, context) if likely else named((game, sides, context))
        teams, who = players.teams([x], p)
        rows = [r for _, rs, _ in sides for r in rs if r["minutes"] > 0]
        guess = {}
        for r in rows:
            hit, n = done.get(r["player"], (0, 0))
            a, b = by_group[group(r["pos"])]
            guess[r["player"]] = (hit + 8 * a / b) / (n + 8)
        # The lineups are drawn before a simulated game starts, so the games themselves need not be played here.
        out.append((x, first.of_sim(Sim(teams, 300, 5), 0, who, x[1], game["spread"], history, fit), seen["first"], guess))
        waiting.append((game["tip"] + first.features.OVER, rows))
    return out


def doubles(job):
    xs, seed, sims = job
    sim, who = simulate(xs, players.params(), seed, sims)
    twice, out = double.params(), {}
    for i, j, k, r in who:
        box = sim.box[i * sims:(i + 1) * sims, j, k]
        box = box[box[:, B["SEC"]] > 0]
        if r["minutes"] > 0 and len(box) >= 20:
            out[xs[i][0]["game_id"], r["player"]] = double.own(box, twice), is_double(r)
    return out


def miss(p, y):
    return -np.log(np.clip(np.where(y, p, 1 - p), 1e-4, 1))


def per_game(v, g):
    """(average, its standard error), one game counting as one piece of evidence."""
    _, at = np.unique(g, return_inverse=True)
    t = np.bincount(at, v - v.mean())
    return f"{v.mean():+.4f} ± {np.sqrt((t ** 2).sum()) / len(v):.4f}"


def buckets(p, y, edges):
    k = np.digitize(p, edges)
    for i in range(len(edges) + 1):
        m = k == i
        if m.any():
            said, got = p[m].mean(), y[m].mean()
            print(f"    {m.sum():5d} players: said {said:.3f}, happened {got:.3f} ({(got - said) / np.sqrt((p[m] * (1 - p[m])).mean() / m.sum()):+.1f} standard errors)")


def bets(p, price, y, g):
    win = np.where(price < 0, 100 / np.abs(price), np.abs(price) / 100)
    got, said = np.where(y, win, -1.), p * win - (1 - p)
    for name, m in (("every bet", said > -9), ("where we expect a gain", said > 0), ("a gain over 10%", said > .1)):
        if m.any():
            print(f"    {name}: {m.sum()} bets, expected {said[m].mean():+.3f}, got {per_game(got[m], g[m])} per $1")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("season", type=int)
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--sims", type=int, default=500)
    ap.add_argument("--likely", action="store_true", help="with the likely starters, as before lineups are out")
    a = ap.parse_args()
    found = games(a.season, a.likely)[::a.every]
    with ThreadPoolExecutor(8) as ex:
        prices = list(ex.map(lambda x: feed.specials(x[0][0]["game_id"]), found))
    print(f"{len(found)} games, {sum(bool(x['first']) for x in prices)} with first basket prices")

    rows = [(x[0]["game_id"], c, who == made, sold["first"].get(who)) for (x, chances, made, _), sold in zip(found, prices) for r in (r for _, rs, _ in x[1] for r in rs if r["starter"]) if (who := r["player"]) in chances and (c := chances[who][0]) > 0]
    g, p, y = np.array([r[0] for r in rows]), np.array([r[1] for r in rows]), np.array([r[2] for r in rows])
    print("First basket, players who started\n  gain in log loss on 10% each, per game:", per_game(np.log(p[y] / .1), g[y]))
    buckets(p, y, FLOORS["first"])
    full = {k for k, n in zip(*np.unique([r[0] for r in rows if r[3]], return_counts=True)) if n == 10}
    d = [r for r in rows if r[0] in full]
    g, p, y, price = (np.array([r[i] for r in d]) for i in range(4))
    said = np.where(price < 0, -price / (100. - price), 100 / (100. + price))
    _, at = np.unique(g, return_inverse=True)
    theirs, ours = said / np.bincount(at, said)[at], p / np.bincount(at, p)[at]
    print(f"  against DraftKings with its cut removed, {len(full)} games (above zero is better than DraftKings):", per_game(np.log(ours[y] / theirs[y]), g[y]))
    bets(p, price, y, g)

    jobs = [([x[0] for x in found[i:i + BATCH]], 7 + i, a.sims) for i in range(0, len(found), BATCH)]
    with ProcessPoolExecutor(mp_context=get_context("spawn")) as ex:
        got = {k: v for x in ex.map(doubles, jobs) for k, v in x.items()}
    guess, sold = {x[0][0]["game_id"]: x[3] for x in found}, {x[0][0]["game_id"]: s["double"] for x, s in zip(found, prices)}
    keys = list(got)
    g, p, y, plain = np.array([k[0] for k in keys]), np.array([got[k][0] for k in keys]), np.array([got[k][1] for k in keys]), np.array([guess[k[0]][k[1]] for k in keys])
    print("Double-doubles, the simulator's own chance\n  gain in log loss on his own past rate, per player:", per_game(miss(plain, y) - miss(p, y), g))
    buckets(p, y, FLOORS["double"])
    m, twice = np.array([k[1] in sold[k[0]] for k in keys]), double.params()
    price = np.array([sold[k[0]][k[1]] for k, on in zip(keys, m) if on])
    g, p, y = g[m], p[m], y[m]
    theirs, shown = np.array([double.book(v, twice) for v in price]), np.array([double.shown(a, v, twice) for a, v in zip(p, price)])
    print("  against DraftKings with its cut removed (above zero is better than DraftKings):", per_game(miss(theirs, y) - miss(p, y), g), "| as shown on the page:", per_game(miss(theirs, y) - miss(shown, y), g))
    bets(p, price, y, g)


if __name__ == "__main__":
    main()
