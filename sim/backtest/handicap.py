"""Learns what each input of models/handicap.py is worth from past closing lines, and checks the spread against real results.

    python -m sim.backtest.handicap [--first 2021] [--save]

The closing line is the teacher, not an input: what a team brings to a game is worked out from what was public an hour before kickoff. A line is less
noisy than a score, so it says what a missing lineman is worth from far fewer games. Every season is scored with sizes learned from the others.
The sizes that are saved never come from the newest season, so no line of a season under way is behind any number. Run it again after each season.
"""
import argparse
import json
from datetime import timedelta
from multiprocessing import get_context

import numpy as np
import polars as pl

from ..ingest.store import Store
from ..models.handicap import NAMES, PATH, Handicap
from ..models.strength import Strength, scored
from ..timeutil import pregame

PULL = 10   # pulls sizes toward zero, in games on inputs of equal spread


def week(job):
    """One row per game: how much more the home team brings than the away team, by input."""
    season, number = job
    store, out = Store(), []
    games = store.table("schedule").unique("game_id", keep="last").join(store.table("results").select("game_id"), on="game_id", how="semi").filter((pl.col("season") == season) & (pl.col("week") == number)).sort("kickoff", "game_id")
    if not len(games):
        return out
    view = store.view(games["kickoff"][0] - timedelta(minutes=70))
    h = Handicap(view, season, Strength(scored(view.read("plays"))).rate(view.at, season), {"home": 0, "points": dict.fromkeys(NAMES, 0)})
    for kick in games["kickoff"].unique().sort():
        now, view = games.filter(pl.col("kickoff") == kick).to_dicts(), store.view(pregame(kick))
        gone, qbs = h.missing(view, now), {g: (a, b) for g, a, b in view.latest("gameday", ["game_id"]).select("game_id", "home_qb_id", "away_qb_id").iter_rows()}
        for g in now:
            home, away = (h.inputs(g[f"{w}_team"], qbs.get(g["game_id"], (None, None))[i], gone[g["game_id"], g[f"{w}_team"]], number) for i, w in enumerate(("home", "away")))
            out.append({"game_id": g["game_id"], "season": season, "week": number, "home": float(g["location"] != "Neutral"), **{k: float(home[k] - away[k]) for k in NAMES}})
    return out


def table(first, workers=4):
    store = Store()
    jobs = store.table("schedule").join(store.table("results").select("game_id"), on="game_id", how="semi").filter(pl.col("season") >= first).select("season", "week").unique().sort("season", "week").rows()
    with get_context("spawn").Pool(workers) as pool:
        rows = [r for part in pool.imap(week, jobs, chunksize=4) for r in part]
    d = pl.DataFrame(rows, infer_schema_length=None).join(store.table("lines").sort("as_of").unique("game_id", keep="last").select("game_id", "spread_line"), on="game_id")
    d = d.join(store.table("results").select("game_id", (pl.col("home_score") - pl.col("away_score")).cast(pl.Float64).alias("margin")), on="game_id")
    return d.drop_nulls().sort("season", "week", "game_id")


def fit(d):
    """Points per unit of home field and of every input. There is no constant, so only home field can favor a side."""
    x, y = d.select("home", *NAMES).to_numpy(), d["spread_line"].cast(pl.Float64).to_numpy()
    size = x.std(0) + 1e-9
    z = x / size
    return np.linalg.solve(z.T @ z + PULL * np.eye(z.shape[1]), z.T @ y) / size


def expected(d, b):
    return d.select("home", *NAMES).to_numpy() @ b


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", type=int, default=2021, help="first season to learn from; the store needs one more before it")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    d = table(a.first)
    miss = lambda x, y: f"{np.mean((x - y) ** 2):.1f}"
    for s in d["season"].unique().sort():
        k = d.filter(pl.col("season") == s)
        y = k["margin"].to_numpy()
        print(s, len(k), "squared error of our spread", miss(expected(k, fit(d.filter(pl.col("season") != s))), y), "closing line", miss(k["spread_line"].to_numpy(), y))
    b = fit(d.filter(pl.col("season") < d["season"].max()))
    out = {"home": round(float(b[0]), 3), "points": {k: round(float(v), 4) for k, v in zip(NAMES, b[1:])}}
    print(json.dumps(out, indent=1))
    if a.save:
        PATH.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
