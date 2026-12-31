"""Fits the trees of nba/minutes.py on every season before the test season.

    python -m nba.ingest --seasons 2022 2026
    python -m nba.fit_minutes        # rewrites nba/params/minutes.json.gz and starts.json.gz
"""
import argparse
import gzip
import json
from datetime import timedelta

import lightgbm as lgb
import numpy as np

from . import features, minutes
from .shape import SEASONS

SETTINGS = {"objective": "l2", "learning_rate": .03, "num_leaves": 31, "min_child_samples": 200, "feature_fraction": .6, "bagging_fraction": .7, "bagging_freq": 1, "lambda_l2": 10,
            "verbose": -1, "num_threads": 4, "deterministic": True, "force_row_wise": True}
ROUNDS, MODELS = 450, 3
STARTS = SETTINGS | {"objective": "binary", "num_leaves": 15, "min_child_samples": 300, "lambda_l2": 20, "seed": 1}
START_ROUNDS, EARLY = 300, timedelta(hours=36)  # as known when our own lines are made


def starters(seasons):
    """(facts, whether he started) of everyone who could play, playoffs left out."""
    x, y = [], []
    for game, sides, _ in features.walk(range(seasons[0] - 1, seasons[-1] + 1), seasons[0], early=EARLY):
        if game["season_type"] != features.PLAYOFFS:
            for _, rows, feats in sides:
                x += [[float(f[k]) for k in minutes.START_FACTS] for f in feats]
                y += [float(bool(r["starter"])) for r in rows]
    return np.array(x), np.array(y)


def save_starts(path, seasons):
    x, y = starters(seasons)
    model = lgb.train(STARTS, lgb.Dataset(x, y), START_ROUNDS)
    write(path, {"facts": minutes.START_FACTS, "trees": ["starts"], "seasons": list(seasons), "rows": len(y), "starts": minutes.flat(model.dump_model()["tree_info"])})
    print(f"{len(y)} rows from {seasons[0]} to {seasons[-1]}, {path.stat().st_size / 1e6:.1f} MB")


def table(seasons):
    """(facts, whether he started, minutes) of everyone who played, playoffs left out, with overtime squeezed into 48 minutes."""
    x, first, y = [], [], []
    for game, sides, _ in features.walk(range(seasons[0] - 1, seasons[-1] + 1), seasons[0]):
        if game["season_type"] == features.PLAYOFFS:
            continue
        for _, rows, feats in sides:
            length = sum(r["minutes"] for r in rows) / 240
            for r, f in zip(rows, feats):
                if r["minutes"] > 0:
                    x.append([float(f[k]) for k in minutes.USUAL_FACTS])
                    first.append(float(bool(r["starter"])))
                    y.append(r["minutes"] / length)
    return np.array(x), np.array(first), np.array(y)


def depth(model):
    """The longest way from the top of a tree to a leaf."""
    most = 0
    for left, right in zip(model[2], model[3]):
        at = {0: 0}
        for k in range(len(left)):
            if k in at and left[k] != k:
                at[left[k]] = at[right[k]] = at[k] + 1
        most = max(most, *at.values())
    return most


def fit(x, y, rounds=ROUNDS):
    """MODELS fits that differ in their seed, as one set of trees."""
    found = [lgb.train(SETTINGS | {"seed": k}, lgb.Dataset(x, y), rounds) for k in range(MODELS)]
    return minutes.flat([t for m in found for t in m.dump_model()["tree_info"]])


def write(path, out):
    """`out["trees"]` names the sets of trees in it."""
    out["depth"] = max(depth(out[k]) for k in out["trees"])
    with open(path, "wb") as f, gzip.GzipFile("", "wb", mtime=0, fileobj=f) as z:
        z.write(json.dumps(out, separators=(",", ":")).encode())


def save(path, seasons):
    x, first, y = table(seasons)
    out = {"facts": minutes.USUAL_FACTS, "trees": ["usual", "lineup"], "seasons": list(seasons), "rows": len(y), "models": MODELS, "usual": fit(x, y), "lineup": fit(np.column_stack([x, first]), y)}
    write(path, out)
    print(f"{len(y)} rows from {seasons[0]} to {seasons[-1]}, {path.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs=2, default=(SEASONS[0] - 1, SEASONS[-1]))
    a = ap.parse_args()
    save(minutes.PATH, range(a.seasons[0], a.seasons[1] + 1))
    save_starts(minutes.STARTS, range(a.seasons[0], a.seasons[1] + 1))
