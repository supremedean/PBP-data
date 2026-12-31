"""Fits how far a man's minutes can end up from what we expect, for nba/players.py, on every season before the test season.

    python -m nba.ingest --seasons 2022 2026
    python -m nba.fit_spread --every 5 --workers 4      # after nba.fit_minutes; rewrites `spread`, `lineup_spread` and `spread_more` in nba/params/players.json

The engine adds foul trouble, blowouts and overtime by itself, so the curve can't be read off real misses. Games are simulated from a flat curve,
and it is moved until simulated minutes miss by as much as real ones at the 5, 10, 20, 80, 90 and 95% marks, for each level of minutes.
The minutes trees know the seasons they were fitted on and miss by less there, so each season is simulated with trees fitted for the purpose on the seasons before it.
"""
import argparse
import json
import tempfile
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from . import features, fit_minutes, players
from .backtest import named
from .engine import B
from .project import simulate
from .shape import SEASONS

AT = [4., 9., 14., 18., 22., 26., 30., 34., 37.]
MARKS, NORMAL = np.array([.05, .1, .2]), np.array([1.645, 1.282, .842])
START = [6.5] * len(AT)  # the same for every fit, so that a fit can be made again
SIMS, POINTS, ROUNDS, WINDOW = 200, 50, 4, 2.2


def ridge_gamma(x, y, free, pull=30., steps=60):
    """Weights w so that y averages exp(x @ w), for y whose spread grows with its size. The first `free` weights aren't pulled toward zero."""
    w = np.zeros(x.shape[1])
    w[0] = np.log(y.mean())
    hold = np.eye(len(w)) * pull
    hold[:free, :free] = 0
    for _ in range(steps):
        ratio = y / np.exp(x @ w)
        w += np.clip(np.linalg.solve((x * ratio[:, None]).T @ x + hold + 1e-6 * np.eye(len(w)), x.T @ (ratio - 1) - hold @ w), -1, 1)
    return w


def more(games, p):
    """The weights of players.surprise, from how squared misses grow with it at the same level of minutes. Overtime is squeezed into 48 minutes."""
    level, x, miss = [], [], []
    for game, sides, _ in games:
        for _, rows, feats in sides:
            length = sum(r["minutes"] for r in rows) / 240
            keep, m, *_ = players.side(feats, p[game["season"]])
            for k, usual in zip(keep, m):
                if rows[k]["minutes"] > 0 and usual > 8:
                    level.append((usual - 24) / 10); x.append(players.surprise(feats[k], usual)); miss.append(min((rows[k]["minutes"] / length - usual) ** 2, 225))
    level, x, usual = np.array(level), np.array(x), np.mean(x, 0)
    w = ridge_gamma(np.column_stack([level[:, None] ** np.arange(4), x - usual]), np.array(miss), 4)
    return {"weight": (w[4:] / 2).round(3).tolist(), "usual": usual.round(3).tolist()}


def misses(job):
    """[simulated average, real miss from it, simulated misses at even steps] for everyone who played."""
    games, p, seed = job
    sim, who = simulate(games, p, seed, SIMS, trials=(150, 150))
    out = []
    for i, j, k, r in who:
        sec = sim.box[i * SIMS:(i + 1) * SIMS, j, k, B["SEC"]] / 60
        sec = sec[sec > 0]
        if r["minutes"] > 0 and len(sec) >= 50:
            out.append([sec.mean(), r["minutes"] - sec.mean(), *(np.quantile(sec, (np.arange(POINTS) + .5) / POINTS) - sec.mean())])
    return out


def moved(spread, found):
    """The curve after one round."""
    out = np.array(spread)
    for i, a in enumerate(AT):
        near = found[abs(found[:, 0] - a) < WINDOW]
        if len(near) < 80:
            continue
        real, simulated = near[:, 1] - near[:, 1].mean(), near[:, 2:].ravel()
        size = lambda v: ((np.quantile(v, np.r_[MARKS, 1 - MARKS]) / np.r_[NORMAL, NORMAL]) ** 2).mean()
        out[i] = np.sqrt(np.clip(out[i] ** 2 + .9 * (size(real) - size(simulated)), 1.5, 120))
    return out


def fit(games, p, key, ex, trees):
    """games is one list for each season, trees the files that go with them."""
    for n in range(ROUNDS):
        jobs = [(part[i:i + 12], p | {"minutes_trees": trees[s]}, 7777 * n + i) for s, part in games.items() for i in range(0, len(part), 12)]
        p = p | {key: moved(p[key], np.array([r for part in ex.map(misses, jobs) for r in part])).round(2).tolist()}
        print(key, n + 1, p[key], flush=True)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs=2, default=SEASONS[-2:])
    ap.add_argument("--every", type=int, default=5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path, default=players.PATH)
    a = ap.parse_args()
    games = [x for x in features.walk(range(a.seasons[0] - 2, a.seasons[1] + 1), a.seasons[0]) if x[0]["season_type"] != features.PLAYOFFS]
    p = players.params()
    with tempfile.TemporaryDirectory() as folder, ProcessPoolExecutor(a.workers, mp_context=get_context("spawn")) as ex:
        trees = {s: Path(folder) / f"{s}.json.gz" for s in range(a.seasons[0], a.seasons[1] + 1)}
        for s, path in trees.items():
            fit_minutes.save(path, range(SEASONS[0] - 1, s))
        p |= {"spread_at": AT, "spread": START, "lineup_spread": START, "spread_more": more(games, {s: p | {"minutes_trees": t} for s, t in trees.items()})}
        print("spread_more", p["spread_more"], flush=True)
        some = lambda first: {s: [x for x in games if x[0]["season"] == s][first::a.every] for s in trees}
        p = fit(some(0), p, "spread", ex, trees)
        p = fit({s: [named(x) for x in part] for s, part in some(1).items()}, p, "lineup_spread", ex, trees)
    a.out.write_text(json.dumps(p, indent=1) + "\n")


if __name__ == "__main__":
    main()
