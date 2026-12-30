"""Fits the trees of nba/rates.py: what a man tries a minute, then his points at those rates, on every season before the test season.

    python -m nba.ingest --seasons 2022 2026
    python -m nba.fit_rates        # rewrites nba/params/rates.json.gz and points.json.gz
"""
import argparse

import lightgbm as lgb
import numpy as np

from . import features, minutes, players, rates
from .fit_minutes import write
from .engine import R
from .minutes import flat
from .shape import SEASONS

SETTINGS = {"objective": "poisson", "learning_rate": .03, "num_leaves": 15, "min_data_in_leaf": 400, "feature_fraction": .5, "bagging_fraction": .7, "bagging_freq": 1, "lambda_l2": 20, "verbose": -1,
            "num_threads": 4, "seed": 1, "deterministic": True, "force_row_wise": True}
ROUNDS = 250
POINTS, POINT_ROUNDS = SETTINGS | {"lambda_l2": 40}, 200


def table(seasons):
    """One entry for each team in a game, playoffs left out: (facts, usual rates, feats, who counts, minutes, what they did, points). Those who played five minutes count."""
    for game, sides, context in features.walk(range(seasons[0] - 1, seasons[-1] + 1), seasons[0]):
        if game["season_type"] == features.PLAYOFFS:
            continue
        for j, (_, rows, feats) in enumerate(sides):
            usual = np.array([players.rates(f) for f in feats])
            counts = np.array([r["minutes"] >= 5 and f["games"] >= 3 for r, f in zip(rows, feats)], bool)
            yield (rates.facts(feats, usual, context[1 - j][2], game["total"]), usual, [{"windows": f["windows"]} for f in feats], counts, np.array([r["minutes"] for r in rows]),
                   np.array([[r[s] for s in rates.RATES.values()] for r in rows]), np.array([2 * r["two_m"] + 3 * r["three_m"] + r["ftm"] for r in rows]))


def grow(settings, rounds, x, expected, y):
    """(trees, the number that keeps the total right). `expected` is what the usual rates give in his minutes."""
    expected = np.maximum(expected, 1e-3)
    expected *= y.sum() / expected.sum()
    model = lgb.train(settings, lgb.Dataset(x, y, init_score=np.log(expected)), rounds)
    return flat(model.dump_model()["tree_info"]), float(expected.sum() / (expected * np.exp(model.predict(x, raw_score=True))).sum())


def save(path, points, seasons):
    sides = list(table(seasons))
    x, own, m, y, scored = (np.concatenate([s[k][s[3]] for s in sides]) for k in (0, 1, 4, 5, 6))
    about = {"seasons": list(seasons), "rows": len(m)}
    out = about | {"facts": rates.FACTS, "trees": list(rates.RATES), "level": {}}
    for k, n in enumerate(rates.RATES):
        out[n], out["level"][n] = grow(SETTINGS, ROUNDS, x, own[:, R[n]] * m, y[:, k])
    write(path, out)
    trees, seen, expected = minutes.unpack(path, rates.FACTS), [], []
    for f, usual, feats, counts, played, *_ in sides:
        now = usual * rates.volumes(f, usual, trees)
        seen.append(rates.point_facts(f, feats, now)[counts])
        expected.append((sum(rates.scored(now)) * played)[counts])
    grown, level = grow(POINTS, POINT_ROUNDS, np.concatenate(seen), np.concatenate(expected), scored)
    write(points, about | {"facts": rates.POINT_FACTS, "trees": ["points"], "level": {"points": level}, "points": grown})
    print(f"{len(m)} rows from {seasons[0]} to {seasons[-1]}, {(path.stat().st_size + points.stat().st_size) / 1e6:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs=2, default=(SEASONS[0] - 1, SEASONS[-1]))
    a = ap.parse_args()
    save(rates.PATH, rates.POINTS, range(a.seasons[0], a.seasons[1] + 1))
