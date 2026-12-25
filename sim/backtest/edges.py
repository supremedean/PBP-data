"""Would the edges the site shows have paid? Replays that rule on past closing prices.

    python -m sim.backtest.edges sim/cache/backtest/scores_*.parquet [--prices games.parquet] [--out data/sim/edges.json]

The saved file covers every bet the simulator gave an average gain, the ones with a plus sign on the site. The printout also
covers the stricter rule the site uses to name a bet: a gain bigger than the luck in the number of sims. Score files are described in sim.backtest.lines. Prices come from nflverse's games file.
"""
import argparse
import json

import numpy as np
import polars as pl

from ..ingest.store import Store
from .lines import chance

BETS = {"spread": ("spread_line", "home_spread_odds", "away_spread_odds"), "win": (None, "home_moneyline", "away_moneyline"), "total": ("total_line", "over_odds", "under_odds")}


def payout(price):
    return 100 / -price if price < 0 else price / 100


def sides(home, away, real_home, real_away, prices):
    """Both sides of every market with a price: the simulator's chance, the book's, and what a bet of 1 was said to return and did."""
    home, away, out = np.asarray(home), np.asarray(away), []
    for market, (line, *names) in BETS.items():
        at, costs = 0 if line is None else prices[line], [prices[n] for n in names]
        if at is None or None in costs:
            continue
        x, real = (home + away, real_home + real_away) if market == "total" else (home - away, real_home - real_away)
        cut = float(chance(costs[0]) + chance(costs[1]))
        for side, (sign, cost) in enumerate(zip((1, -1), costs)):
            won, lost = float((sign * (x - at) > 0).mean()), float((sign * (x - at) < 0).mean())
            if won + lost == 0:
                continue
            sim, pay, end = won / (won + lost), payout(cost), sign * (real - at)
            out.append({"market": market, "side": side, "line": at, "price": cost, "sim": sim, "book": float(chance(cost)) / cut, "said": won * pay - lost, "luck": 2 * (1 + pay) * (sim * (1 - sim) / len(x)) ** 0.5, "got": pay if end > 0 else -1.0 if end < 0 else 0.0})
    return out


def replay(scores, prices, store):
    late = scores.join(store.table("schedule").select("game_id", "kickoff"), on="game_id", how="left").filter(pl.col("kickoff").is_null() | (pl.col("as_of") >= pl.col("kickoff")))
    if len(late):
        raise ValueError(f"{len(late)} games were not simulated from before kickoff, such as {late['game_id'][0]}")
    d = scores.join(prices.select("game_id", "home_score", "away_score", *[c for b in BETS.values() for c in b if c]), on="game_id").drop_nulls(["home_score", "away_score"])
    rows = [{"game_id": r["game_id"], "season": r["season"], **s} for r in d.iter_rows(named=True) for s in sides(r["home"], r["away"], r["home_score"], r["away_score"], r)]
    return pl.DataFrame(rows), len(d)


def summary(bets):
    if not len(bets):
        return {"n": 0}
    got = bets["got"].to_numpy()
    error = 1.96 * got.std(ddof=1) / len(got) ** 0.5 if len(got) > 1 else None
    return {"n": len(got), "record": [int((got > 0).sum()), int((got < 0).sum()), int((got == 0).sum())], "sim": round(bets["sim"].mean(), 4), "book": round(bets["book"].mean(), 4),
            "said": round(bets["said"].mean(), 4), "got": round(float(got.mean()), 4), "range": None if error is None else [round(float(got.mean() - error), 4), round(float(got.mean() + error), 4)]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--prices", default="sim/cache/raw/games.parquet", help="nflverse's games file, parquet or csv")
    ap.add_argument("--out")
    a = ap.parse_args()
    scores = pl.concat([pl.read_parquet(f).select("game_id", "season", "as_of", "home", "away") for f in a.files]).unique("game_id").sort("game_id")
    bets, games = replay(scores, pl.read_csv(a.prices, infer_schema_length=None) if a.prices.endswith(".csv") else pl.read_parquet(a.prices), Store())
    rules = {"named on site": pl.col("said") > pl.col("luck"), "any gain": pl.col("said") > 0, "gain over 5%": pl.col("said") > 0.05}
    for label, rule in rules.items():
        for name, part in [("all", pl.lit(True)), ("2021 to 2023", pl.col("season") <= 2023), ("2024 to 2026", pl.col("season") >= 2024)]:
            for market in BETS:
                print(f"{label:16} {name:13} {market:7}", summary(bets.filter(rule & part & (pl.col("market") == market))))
    dogs = bets.filter((pl.col("market") == "win") & (pl.col("book") < 0.5))
    print("underdogs to win, sim, book, real", round(dogs["sim"].mean(), 4), round(dogs["book"].mean(), 4), round(float((dogs["got"] > 0).sum() / (dogs["got"] != 0).sum()), 4), len(dogs))
    if a.out:
        chosen = bets.filter(rules["any gain"])
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "from": int(scores["season"].min()), "to": int(scores["season"].max()), "games": games, "sims": len(scores["home"][0]), "markets": {m: summary(chosen.filter(pl.col("market") == m)) for m in BETS}}, f, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
