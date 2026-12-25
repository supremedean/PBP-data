"""Fit the win chance on 2016 to 2024 and grade it on everything since. Run: python -m tennis.fit"""
import datetime as dt
import json

import numpy as np

from . import feed, ratings

TRAIN, TEST = (2016, 2024), 2025


def year(r):
    return int(r["m"]["date"][:4])


def took_first(r):
    a, b = (p["sets"][0][0] for p in r["m"]["people"])
    return a > b


def score(p, y):
    p, y = np.array(p), np.array(y, float)
    favorite, hit = np.maximum(p, 1 - p), np.where(p > .5, y, 1 - y)
    bins = []
    for lo in (.5, .55, .6, .65, .7, .75, .8, .85, .9):
        k = (favorite >= lo) & (favorite < (lo + .05 if lo < .9 else 1.01))
        if k.sum() >= 50:
            bins.append([round(float(favorite[k].mean()), 3), round(float(hit[k].mean()), 3), int(k.sum())])
    return {"n": len(y), "right": round(float(hit.mean()), 4), "brier": round(float(np.mean((p - y) ** 2)), 4), "bins": bins}


def main():
    rows, _ = ratings.walk(feed.matches(), ratings.Ranks(feed.rankings()))
    rows = [r for r in rows if r["m"]["status"] == "STATUS_FINAL"]
    out = {"fitted": dt.date.today().isoformat(), "train": TRAIN, "test_from": TEST, "tours": {}}
    for tour in ("atp", "wta"):
        mine = [r for r in rows if r["m"]["tour"] == tour]
        train, test = [r for r in mine if TRAIN[0] <= year(r) <= TRAIN[1]], [r for r in mine if year(r) >= TEST]
        p = {"weights": ratings.fit(train), "five": 1.0, "first": 1.0}
        dot = lambda rs: np.array([np.dot(p["weights"], r["x"]) for r in rs])
        long = [r for r in train if r["m"]["best"] == 5]
        if long:
            p["five"] = ratings.stretch(dot(long), np.array([r["won"] for r in long], float))
        z = np.array([np.log(q / (1 - q)) for q in (ratings.chance(p, r["x"], r["m"]["best"]) for r in train)])
        p["first"] = ratings.stretch(z, np.array([took_first(r) for r in train], float))
        ranks = {"weights": ratings.fit(train, [2]), "five": 1.0}
        model = [ratings.chance(p, r["x"], r["m"]["best"]) for r in test]
        out["tours"][tour] = {**p, "record": score(model, [r["won"] for r in test]),
                              "ranking_only": score([ratings.chance(ranks, r["x"]) for r in test], [r["won"] for r in test]),
                              "first_set": score([ratings.first_set(q, p["first"]) for q in model], [took_first(r) for r in test])}
        for k in ("record", "ranking_only", "first_set"):
            print(tour, k, out["tours"][tour][k])
    ratings.PARAMS.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
