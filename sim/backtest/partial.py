"""The partial-game test: are players coming off a short game projected as well as everyone else?

    python -m sim.backtest.partial <players file from sim.backtest.players>

A short game is one under 40% of the player's usual snaps. Short-game players have smaller roles on average, and small roles are
missed by less, so each one is compared with players who had a normal game and the same projected number (same tenth).
"""
import argparse

import numpy as np
import polars as pl

STATS = {"snaps": 10, "targets": 1.5, "receptions": 1, "rec_yards": 10, "carries": 3, "rush_yards": 12}


def compare(d, stat, least, rounds=500, seed=0):
    """Average miss after a short game, the same for matched players after a normal one, and the 95% range of the ratio."""
    x = d.filter((pl.col("group") != "QB") & (pl.col(f"sim_{stat}") >= least) & (pl.col("history") > 3) & pl.col("share_usual").is_not_null())
    miss, size, short = x[f"crps_{stat}"].to_numpy(), x[f"sim_{stat}"].to_numpy(), x["last_partial"].to_numpy()
    cell = np.searchsorted(np.quantile(size, np.arange(1, 10) / 10), size)
    normal = np.array([miss[~short & (cell == c)].mean() for c in range(10)])
    a, b = miss[short], normal[cell[short]]
    pick = np.random.default_rng(seed).integers(0, len(a), (rounds, len(a)))
    return len(a), a.mean(), b.mean(), *np.quantile(a[pick].mean(1) / b[pick].mean(1), [0.025, 0.975])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    d = pl.read_parquet(ap.parse_args().file)
    print(f"{'':12}{'players':>8}{'short':>8}{'normal':>8}{'ratio':>7}  95% range")
    for stat, least in STATS.items():
        n, a, b, low, high = compare(d, stat, least)
        print(f"{stat:12}{n:8}{a:8.3f}{b:8.3f}{a / b:7.2f}  {low:.2f} to {high:.2f}")
