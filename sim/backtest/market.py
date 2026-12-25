"""Replays past weeks with the engine aimed at our own rating and at the market, and saves every simulated score.

    python -m sim.backtest.market --seasons 2024 2025 [--sims 2000] [--out folder]

Models are fitted at the first kickoff of each week. A closing line is only read one second before its own game.
Writes scores_<version>_<season>.parquet, which sim.backtest.lines grades, and team totals for both versions.
"""
import argparse
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl

from ..calibrate.market import blend
from ..engine.game import Game
from ..features.context import market
from ..ingest.store import Store
from ..models.strength import anchor
from ..models.teams import matchup
from ..project import Models
from ..timeutil import pregame
from .games import STATS, simulated_stats


def week(job):
    season, number, sims = job
    store = Store()
    games = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == number) & (pl.col("game_type") == "REG")).join(store.table("results").select("game_id"), on="game_id", how="semi").sort("kickoff", "game_id")
    models = Models(store.view(games["kickoff"].min() - timedelta(seconds=1)), season)
    games = games.to_dicts()
    pairs = [(g["home_team"], g["away_team"], g["location"] == "Neutral") for g in games]
    style, ours = [matchup(models.effects, *p) for p in pairs], [models.strength.expect(*p) for p in pairs]
    lines = [market(store.view(pregame(g["kickoff"])), g["game_id"]) for g in games]
    scores, totals = [], []
    for version, targets in (("ours", ours), ("market", [blend(o, m) for o, m in zip(ours, lines)])):
        shifts, _ = anchor(models.league, style, targets, sims=4000, seed=season * 100 + number)
        game = Game(models.league, sims * len(games), season * 1000 + number, shifts={k: np.repeat(np.stack([s[k] for s in shifts], 1), sims, 1) for k in shifts[0]})
        stats = simulated_stats(game.play(), sims, len(games))
        for j, g in enumerate(games):
            home, away = game.score[:, j * sims:(j + 1) * sims]
            scores.append({"version": version, "game_id": g["game_id"], "season": season, "week": number, "as_of": pregame(g["kickoff"]), "home": home.tolist(), "away": away.tolist()})
            totals += [{"version": version, "game_id": g["game_id"], "team": g[side], **{s: float(stats[s][j, i]) for s in STATS}} for i, side in enumerate(("home_team", "away_team"))]
    return scores, totals


def run(season, sims, out, workers=4):
    store = Store()
    weeks = sorted(set(store.table("results").filter((pl.col("season") == season) & (pl.col("week") <= 18))["week"]))
    # Fresh processes: polars can hang in forked ones.
    with get_context("spawn").Pool(workers) as pool:
        done = pool.map(week, [(season, w, sims) for w in weeks], chunksize=1)
    scores = pl.DataFrame([r for s, _ in done for r in s], schema_overrides={"home": pl.List(pl.Int16), "away": pl.List(pl.Int16)})
    for version in ("ours", "market"):
        scores.filter(pl.col("version") == version).drop("version").write_parquet(out / f"scores_{version}_{season}.parquet")
    pl.DataFrame([r for _, t in done for r in t]).write_parquet(out / f"totals_{season}.parquet")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs="+", required=True)
    ap.add_argument("--sims", type=int, default=2000)
    ap.add_argument("--out", type=Path, default=Path("sim/cache/backtest/market"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for s in a.seasons:
        run(s, a.sims, a.out)
        print(s, "done", flush=True)
