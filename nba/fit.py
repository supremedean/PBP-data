"""Fits the minutes model and the league averages, using only seasons before the test season.

    python -m nba.fit        # reads nba/cache/rows.parquet, rewrites nba/params/players.json
"""
import json

import numpy as np
import polars as pl

from . import ingest, players
from .engine import RATES
from .shape import SEASONS


def logistic(x, y):
    mean, sd = x.mean(0), x.std(0) + 1e-9
    mean[0], sd[0] = 0, 1
    z, w = (x - mean) / sd, np.zeros(x.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-z @ w))
        w += np.linalg.solve((z * (p * (1 - p))[:, None]).T @ z + 1e-3 * np.eye(len(w)), z.T @ (y - p))
    w /= sd
    w[0] -= (w * mean)[1:].sum()
    return w


def fit(d):
    d = d.filter(pl.col("games") >= 3)
    play = logistic(np.array([players.play_inputs(r) for r in d.iter_rows(named=True)]), (d["minutes"] > 0).to_numpy() * 1.)
    d = d.filter(pl.col("minutes") > 0)
    x = np.array([players.minute_inputs(r) for r in d.iter_rows(named=True)])
    y = d["minutes"].to_numpy()
    at = np.arange(2, 40, 4.)

    def line(x):
        w = np.linalg.lstsq(x, y, rcond=None)[0]
        pred = np.clip(x @ w, .3, 40)
        # A quarter wider than the misses themselves, because making every side add up to 240 minutes narrows them again.
        return w.round(5).tolist(), [round(1.25 * float((y - pred)[abs(pred - a) < 2].std()), 3) for a in at]

    minutes, spread = line(x)
    named = d.with_columns(first=pl.col("starter").cast(pl.Float64))
    lineup, lineup_spread = line(np.array([players.lineup_inputs(r) for r in named.iter_rows(named=True)]))
    # Playoff games are few, so they only get a small correction on top of the same formula.
    late = named.filter("playoffs")

    def correction(inputs, w, starters):
        usual = np.clip(np.array([inputs(r) for r in late.iter_rows(named=True)]) @ np.array(w), 2, 40)
        x = np.array([players.playoff_inputs(r, starters) for r in late.iter_rows(named=True)])
        return np.linalg.lstsq(x, late["minutes"].to_numpy() - usual, rcond=None)[0].round(5).tolist()

    playoffs = {"minutes": correction(players.minute_inputs, minutes, False), "lineup": correction(players.lineup_inputs, lineup, True)}
    # What five average men add up to, weighted by the minutes they play.
    r = np.array([players.rates(f) for f in d.sample(20000, seed=1).iter_rows(named=True)])
    m = d.sample(20000, seed=1)["minutes"].to_numpy()
    average = 5 * (r * m[:, None]).sum(0) / m.sum()
    return {"seasons": sorted(d["season"].unique().to_list()), "rows": len(d), "minutes": minutes, "lineup": lineup, "playoffs": playoffs, "play": play.round(5).tolist(), "spread_at": at.tolist(), "spread": spread, "lineup_spread": lineup_spread,
            "average": average.round(5).tolist(), "rates": list(RATES), "pace": .7, "pace_share": .4, "opponent": {"tov": .7, "fta": .7, "three_a": .7, "ast": .7, "orb": .7}}


if __name__ == "__main__":
    found = fit(pl.read_parquet(ingest.RAW.parent / "rows.parquet").filter(pl.col("season").is_in(SEASONS)))
    players.PATH.write_text(json.dumps(found, indent=1) + "\n")
    print(found)
