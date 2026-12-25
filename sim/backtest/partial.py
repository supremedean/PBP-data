"""The partial-game test: are the ranges honest for players coming off a short game?

The target, set by Dean on 2026-12-25: their 80% ranges hold the result 77% to 83% of the time. How much more they are missed by
than other players is shown too, but that is mostly the situation and not a target.

    python -m sim.backtest.partial <players file from sim.backtest.players>

A short game is one under 40% of the player's usual snaps. Short-game players have smaller roles on average, and small roles are
missed by less, so each one is compared with players who had a normal game and the same projected number (same tenth).
The same comparison for other players whose role is in doubt, none of them off a short game, shows how much of the gap is the situation.
"""
import argparse

import numpy as np
import polars as pl

STATS = {"snaps": 10, "targets": 1.5, "receptions": 1, "rec_yards": 10, "carries": 3, "rush_yards": 12}

# Nobody here had a short game.
OTHERS = {"played far more than usual": pl.col("share_last") >= pl.col("share_usual") + 0.25, "played clearly less, not a short game": pl.col("share_last") <= pl.col("share_usual") - 0.20, "listed as questionable": pl.col("report") == "questionable"}


def compare(d, stat, least, rounds=500, seed=0, who=pl.col("last_partial")):
    """Average miss after a short game (or for `who`), the same for matched players after a normal one, and the 95% range of the ratio."""
    x = d.filter((pl.col("group") != "QB") & (pl.col(f"sim_{stat}") >= least) & (pl.col("history") > 3) & pl.col("share_usual").is_not_null())
    miss, size, short = x[f"crps_{stat}"].to_numpy(), x[f"sim_{stat}"].to_numpy(), x.select(who.fill_null(False)).to_series().to_numpy()
    cell = np.searchsorted(np.quantile(size, np.arange(1, 10) / 10), size)
    plain = ~short & ~x["last_partial"].to_numpy()
    normal = np.array([miss[plain & (cell == c)].mean() for c in range(10)])
    a, b = miss[short], normal[cell[short]]
    pick = np.random.default_rng(seed).integers(0, len(a), (rounds, len(a)))
    return len(a), a.mean(), b.mean(), *np.quantile(a[pick].mean(1) / b[pick].mean(1), [0.025, 0.975])


def coverage(d, stat, least):
    """How many players came off a short game, and the share of their results inside the 80% range."""
    x = d.filter((pl.col("group") != "QB") & (pl.col(f"sim_{stat}") >= least) & pl.col("last_partial"))
    return len(x), x[f"place_{stat}"].is_between(0.1, 0.9).mean()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    d = pl.read_parquet(ap.parse_args().file)
    print("after a short game: players, share inside the 80% range (target 77% to 83%)")
    for stat, least in STATS.items():
        n, inside = coverage(d, stat, least)
        print(f"{stat:12}{n:8}{100 * inside:7.1f}%" if n else f"{stat:12}{n:8}")
    print("\naverage miss, next to players with a normal game")
    print(f"{'':12}{'players':>8}{'short':>8}{'normal':>8}{'ratio':>7}  95% range")
    for stat, least in STATS.items():
        n, a, b, low, high = compare(d, stat, least)
        print(f"{stat:12}{n:8}{a:8.3f}{b:8.3f}{a / b:7.2f}  {low:.2f} to {high:.2f}")
    print("snaps, other players whose role is in doubt")
    for name, who in OTHERS.items():
        n, a, b, low, high = compare(d, "snaps", STATS["snaps"], who=who & ~pl.col("last_partial"))
        print(f"  {name:38}{n:6}{a:8.3f}{b:8.3f}{a / b:7.2f}  {low:.2f} to {high:.2f}")
