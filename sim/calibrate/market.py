"""The market prior: what the spread and total say each team should score, mixed with our own rating.

    python -m sim.calibrate.market     # how much weight our rating deserves, season by season

The result is a target for strength.anchor, which moves the engine until its average score matches. Anchor last, after
injuries, weather and matchups have been added: the closing line already includes them, so adding them on top of it would
count them twice.
"""
from datetime import timedelta

import numpy as np
import polars as pl

# Share of our own rating in the mix. The rest is the market. Fitted by fit_weights(); see sim/REPORTS.md.
OURS = {"margin": 0.0, "total": 0.0}


def blend(model, market, ours=None):
    """Points to aim for as (home, away). model is our own (home, away); market is features.context.market()."""
    if market.get("source", "none") == "none":
        return model
    ours = OURS if ours is None else ours
    margin = ours["margin"] * (model[0] - model[1]) + (1 - ours["margin"]) * market["home_by"]
    total = ours["total"] * (model[0] + model[1]) + (1 - ours["total"]) * market["total"]
    return (total + margin) / 2, (total - margin) / 2


def ratings(store, first=2020):
    """Our rating before every week next to the closing line and the result. One row per game."""
    from ..models.strength import Strength, scored

    schedule, out = store.table("schedule").filter(pl.col("season") >= first).sort("kickoff", "game_id"), []
    played = set(store.table("results")["game_id"])
    for (season, week), games in schedule.group_by("season", "week", maintain_order=True):
        # The first season in the store has nothing before it, so its first month has no rating.
        if (season == schedule["season"].min() and week < 5) or not played & set(games["game_id"]):
            continue
        view = store.view(games["kickoff"].min() - timedelta(seconds=1))
        strength = Strength(scored(view.read("plays"))).rate(view.at, season)
        for g in games.iter_rows(named=True):
            h, a = strength.expect(g["home_team"], g["away_team"], g["location"] == "Neutral")
            out.append((g["game_id"], season, week, float(h - a), float(h + a)))
    d = pl.DataFrame(out, schema=["game_id", "season", "week", "our_margin", "our_total"], orient="row")
    d = d.join(store.table("lines").select("game_id", "spread_line", "total_line"), on="game_id").join(store.table("results").select("game_id", "home_score", "away_score"), on="game_id")
    return d.with_columns((pl.col("home_score") - pl.col("away_score")).alias("margin"), (pl.col("home_score") + pl.col("away_score")).alias("total")).drop("home_score", "away_score")


LINE = {"margin": "spread_line", "total": "total_line"}


def fit_weight(d, what):
    """Best share for our rating by least squares, before limiting it to 0 to 1, with its standard error."""
    line = d[LINE[what]].to_numpy().astype(float)
    x, y = d[f"our_{what}"].to_numpy() - line, d[what].to_numpy() - line
    share = (x @ y) / (x @ x)
    return share, float(np.sqrt(((y - share * x) ** 2).sum() / (len(x) - 1) / (x @ x)))


def fit_weights(d):
    """Shares to use. Our rating gets one only when the evidence for it is more than two standard errors."""
    out = {}
    for what in LINE:
        share, se = fit_weight(d, what)
        out[what] = float(np.clip(share, 0, 1)) if share > 2 * se else 0.0
    return out


def main():
    from ..ingest.store import Store

    d = ratings(Store())
    print("share of our rating that fits best, by season (standard error), and average miss of the line and of our rating")
    for what in LINE:
        for label, x in [(str(s), d.filter(pl.col("season") == s)) for s in sorted(set(d["season"]))] + [("2021-23", d.filter(pl.col("season").is_between(2021, 2023))), ("2024-26", d.filter(pl.col("season") >= 2024))]:
            share, se = fit_weight(x, what)
            miss = [(x[c] - x[what]).abs().mean() for c in (LINE[what], f"our_{what}")]
            print(f"  {what:7}{label:8}{len(x):5} games  {share:+.2f} ({se:.2f})   line {miss[0]:6.2f}   ours {miss[1]:6.2f}")
    print("chosen on 2021 to 2023:", fit_weights(d.filter(pl.col("season").is_between(2021, 2023))))


if __name__ == "__main__":
    main()
