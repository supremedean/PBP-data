"""Fits the trees of nba/rates.py on every season before the test season.

    python -m nba.ingest --seasons 2022 2026
    python -m nba.fit_rates        # rewrites nba/params/rates.json.gz
"""
import argparse

import lightgbm as lgb
import numpy as np

from . import features, players, rates
from .fit_minutes import write
from .engine import R
from .minutes import flat
from .shape import SEASONS

SETTINGS = {"objective": "poisson", "learning_rate": .03, "num_leaves": 15, "min_data_in_leaf": 400, "feature_fraction": .5, "bagging_fraction": .7, "bagging_freq": 1, "lambda_l2": 20, "verbose": -1,
            "num_threads": 4, "seed": 1, "deterministic": True, "force_row_wise": True}
ROUNDS = 250


def table(seasons):
    """(facts, usual rates, minutes, what he did) of everyone who played five minutes, playoffs left out."""
    x, own, m, y = [], [], [], []
    for game, sides, context in features.walk(range(seasons[0] - 1, seasons[-1] + 1), seasons[0]):
        if game["season_type"] == features.PLAYOFFS:
            continue
        for j, (_, rows, feats) in enumerate(sides):
            usual = np.array([players.rates(f) for f in feats])
            found = rates.facts(feats, usual, context[1 - j][2], game["total"])
            for i, (r, f) in enumerate(zip(rows, feats)):
                if r["minutes"] >= 5 and f["games"] >= 3:
                    x.append(found[i])
                    own.append(usual[i])
                    m.append(r["minutes"])
                    y.append([r[s] for s in rates.RATES.values()])
    return np.array(x), np.array(own), np.array(m), np.array(y)


def save(path, seasons):
    x, own, m, y = table(seasons)
    out = {"facts": rates.FACTS, "trees": list(rates.RATES), "seasons": list(seasons), "rows": len(m), "level": {}}
    for k, n in enumerate(rates.RATES):
        expected = np.maximum(own[:, R[n]] * m, 1e-3)
        expected *= y[:, k].sum() / expected.sum()
        model = lgb.train(SETTINGS, lgb.Dataset(x, y[:, k], init_score=np.log(expected)), ROUNDS)
        change = np.exp(model.predict(x, raw_score=True))
        out[n], out["level"][n] = flat(model.dump_model()["tree_info"]), float(expected.sum() / (expected * change).sum())
    write(path, out)
    print(f"{len(m)} rows from {seasons[0]} to {seasons[-1]}, {path.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs=2, default=(SEASONS[0] - 1, SEASONS[-1]))
    a = ap.parse_args()
    save(rates.PATH, range(a.seasons[0], a.seasons[1] + 1))
