"""Usual minutes of everyone available, from decision trees that know who is newly out, who just came back and where a man ranks on his team.

The trees are fitted by nba/fit_minutes.py and read here without the library that made them, so a live run needs nothing new."""
import gzip
import json
from functools import cache
from pathlib import Path

import numpy as np

PATH = Path(__file__).resolve().parent / "params" / "minutes.json.gz"
FACTS = ("fast", "slow", "mean", "started", "moved", "away_days", "gone_same", "gone_other", "back_to_back", "played", "last_game", "five", "evidence", "games", "group", "rank",
         "new_same", "new_other", "old_same", "old_other", "back_same", "back_other", "own_away", "ahead", "regulars", "same_group", "favored", "gap")


STARTS = PATH.with_name("starts.json.gz")
ROLE = ("run", "run_before", "older", "unsteady", "with_team")  # features.Player.role
USUAL_FACTS, START_FACTS = (*FACTS, *ROLE), (*FACTS, "last_start", "run", "run_before")
DRAW = .7  # power on the odds with which a draw of five starts each man as often as he is said to


def flat(info):
    """The `tree_info` of LightGBM models as arrays: {feature, cut, left, right, value}, one row a tree. A leaf points at itself."""
    trees = []
    for t in info:
        rows = []

        def walk(x):
            k = len(rows)
            rows.append(None)
            if "leaf_value" in x:
                rows[k] = [0, 0., k, k, round(x["leaf_value"], 5)]
            else:
                rows[k] = [x["split_feature"], x["threshold"], walk(x["left_child"]), walk(x["right_child"]), 0.]
            return k
        walk(t["tree_structure"])
        trees.append(rows)
    most = max(map(len, trees))
    whole = [t + [[0, 0., k, k, 0.] for k in range(len(t), most)] for t in trees]
    return [[[row[c] for row in t] for t in whole] for c in range(5)]


def unpack(path, facts):
    """What a fitting script saved: every set of trees as arrays ready for `run`, other entries as they are."""
    with gzip.open(path, "rt") as f:
        d = json.load(f)
    if tuple(d["facts"]) != tuple(facts):
        raise ValueError(f"{path} was fitted on other facts")
    ready = lambda m: tuple(np.array(a, float if i in (1, 4) else np.int32) for i, a in enumerate(m))
    return d | {k: ready(m) for k, m in d.items() if k in d["trees"]}


@cache
def load(path=PATH, facts=USUAL_FACTS):
    return unpack(path, facts)


def run(trees, x, depth):
    """The sum over all trees for each row of x."""
    feature, cut, left, right, value = trees
    t, r = np.arange(len(feature))[None], np.arange(len(x))[:, None]
    at = np.zeros((len(x), len(feature)), np.int32)
    for _ in range(depth):
        at = np.where(x[r, feature[t, at]] <= cut[t, at], left[t, at], right[t, at])
    return value[t, at].sum(1)


def usual(feats, named, trees=None):
    """Minutes for each player of one team before the 240 are shared out. `named`: this game's five are known."""
    trees = trees or load()
    x = np.array([[float(f[k]) for k in USUAL_FACTS] + ([float(f["first"])] if named else []) for f in feats])
    return run(trees["lineup" if named else "usual"], x, trees["depth"]) / trees["models"]


def starting(feats, trees=None):
    """Chance to start for each player of one team, from trees fitted by nba/fit_minutes.py. They add up to five over those who will more likely play than not."""
    trees = trees or load(STARTS, START_FACTS)
    odds = run(trees["starts"], np.array([[float(f[k]) for k in START_FACTS] for f in feats]), trees["depth"])
    here = np.array([f.get("chance", 1.) >= .5 for f in feats])
    for _ in range(30):
        p = 1 / (1 + np.exp(-odds))
        odds = odds + np.clip((5 - p[here].sum()) / max((p * (1 - p))[here].sum(), .05), -1, 1)
    return np.clip(1 / (1 + np.exp(-odds)), .001, .999)


def lineups(rng, chance, here):
    """[n, players]: who starts. chance is what `starting` gives, here [n, players] who can play. Always five, each man about as often as he is said to."""
    w = np.clip((chance / (1 - chance)) ** DRAW, 1e-3, 1e3)
    key = np.where(here, rng.random(here.shape) ** (1 / w), -1)
    out = np.zeros(here.shape, bool)
    np.put_along_axis(out, np.argpartition(-key, 5, -1)[:, :5], True, -1)
    return out
