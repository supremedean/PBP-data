"""Simulates one game from what is public right now.

    python -m sim.project 2026_17_BUF_NE [--at 2026-12-26T12:00Z] [--sims 10000] [--seed 0]

Teams only for now: no injuries, weather or market lines yet, so treat the output as a work in progress.
"""
import argparse
from datetime import datetime

import polars as pl

from .engine.game import Game
from .ingest.store import Store
from .models.league import SEASONS, League, fit
from .models.strength import Strength, anchor, scored
from .models.teams import matchup, team_effects
from .timeutil import UTC, iso, pregame, utc


class Models:
    """Everything fitted at one moment, shared by all games projected then."""

    def __init__(self, view, season):
        plays = view.read("plays").filter(pl.col("season") >= season - SEASONS)
        self.league = League(fit(plays, view.at))
        self.effects = team_effects(plays.filter(pl.col("season") > season - SEASONS), self.league, view.at, season)
        self.strength = Strength(scored(view.read("plays"))).rate(view.at, season)

    def shifts(self, games, seed=0):
        """games: (home, away, neutral) for each. Returns their shifts and target points."""
        targets = [self.strength.expect(*g) for g in games]
        return anchor(self.league, [matchup(self.effects, *g) for g in games], targets, seed=seed)[0], targets


def project(store, game_id, at=None, sims=10_000, seed=0):
    row = store.table("schedule").filter(pl.col("game_id") == game_id)
    if not len(row):
        raise KeyError(f"{game_id} is not on the schedule")
    at = utc(at) if at else min(pregame(row["kickoff"][0]), datetime.now(UTC))
    view = store.view(at)
    g = view.read("schedule").filter(pl.col("game_id") == game_id).row(0, named=True)
    if at >= g["kickoff"]:
        raise ValueError(f"{game_id}: {iso(at)} is not before kickoff {iso(g['kickoff'])}")
    models = Models(view, g["season"])
    shifts, _ = models.shifts([(g["home_team"], g["away_team"], g["location"] == "Neutral")], seed + 1)
    game = Game(models.league, sims, seed, g["game_type"] != "REG", shifts[0])
    return g, at, game, game.play()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("game_id")
    ap.add_argument("--at")
    ap.add_argument("--sims", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    g, at, game, _ = project(Store(), a.game_id, a.at, a.sims, a.seed)
    m, t = game.score[0] - game.score[1], game.score.sum(0)
    q = lambda x: " to ".join(f"{v:.0f}" for v in pl.Series(x).to_frame("x").select(pl.col("x").quantile(0.1).alias("a"), pl.col("x").quantile(0.9).alias("b")).row(0))
    print(f"{g['away_team']} at {g['home_team']}, as of {iso(at)}, {a.sims} sims, seed {a.seed}")
    print(f"{g['home_team']} win {100 * (m > 0).mean():.0f}%, {g['away_team']} win {100 * (m < 0).mean():.0f}%, tie {100 * (m == 0).mean():.1f}%")
    print(f"average score {g['home_team']} {game.score[0].mean():.1f}, {g['away_team']} {game.score[1].mean():.1f}; 80% range: margin {q(m)}, total {q(t)}")
