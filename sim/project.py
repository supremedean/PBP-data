"""Simulates one game from what is public right now.

    python -m sim.project 2026_17_BUF_NE [--at 2026-12-26T12:00Z] [--sims 10000] [--seed 0]

Teams and players, but no weather or market lines yet, so treat the output as a work in progress.
"""
import argparse
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import polars as pl

from .engine.cast import Cast, box_score, distributions
from .engine.game import Game
from .ingest.store import Store
from .models.league import SEASONS, League, fit
from .models.players import player_effects
from .models.strength import Strength, anchor, scored
from .models.teams import matchup, team_effects
from .models.usage import Usage
from .timeutil import UTC, iso, pregame, utc


class Models:
    """Everything fitted at one moment, shared by all games projected then."""

    def __init__(self, view, season):
        plays = view.read("plays").filter(pl.col("season") >= season - SEASONS)
        self.league = League(fit(plays, view.at))
        self.effects = team_effects(plays.filter(pl.col("season") > season - SEASONS), self.league, view.at, season)
        self.plays, self.season = plays.filter(pl.col("season") > season - SEASONS), season
        self.strength = Strength(scored(view.read("plays"))).rate(view.at, season)

    def shifts(self, games, seed=0):
        """games: (home, away, neutral) for each. Returns their shifts and target points."""
        targets = [self.strength.expect(*g) for g in games]
        return anchor(self.league, [matchup(self.effects, *g) for g in games], targets, seed=seed)[0], targets


    def cast(self, view, games, sims, seed=0, steady=None):
        """Players for each (game_id, home, away), as they look in `view`, which may be newer than the team fit."""
        usage = Usage(view, self.season)
        groups = dict(usage.everyone.iter_rows())
        return Cast(usage, *player_effects(self.plays, self.league, self.effects, view.at, groups), games, sims, seed, steady)


@dataclass
class Projection:
    """One simulated game. `steps` holds what the score would be before each kind of information was added."""
    info: dict
    at: datetime
    game: Game
    log: dict
    cast: Cast
    box: dict
    steps: list

    def distributions(self):
        g = self.info
        return distributions(self.cast, self.box, [(g["game_id"], g["home_team"], g["away_team"])], self.at)


def project(store, game_id, at=None, sims=10_000, seed=0, step_sims=2000):
    row = store.table("schedule").filter(pl.col("game_id") == game_id)
    if not len(row):
        raise KeyError(f"{game_id} is not on the schedule")
    at = utc(at) if at else min(pregame(row["kickoff"][0]), datetime.now(UTC))
    view = store.view(at)
    g = view.read("schedule").filter(pl.col("game_id") == game_id).row(0, named=True)
    if at >= g["kickoff"]:
        raise ValueError(f"{game_id}: {iso(at)} is not before kickoff {iso(g['kickoff'])}")
    models = Models(view, g["season"])
    home, away, playoff = g["home_team"], g["away_team"], g["game_type"] != "REG"
    shifts, _ = models.shifts([(home, away, g["location"] == "Neutral")], seed + 1)

    def run(n, shifts, cast=None):
        game = Game(models.league, n, seed, playoff, shifts, cast)
        return game, game.play()

    def step(name, *setup):
        game, log = run(step_sims, *setup)
        # With players on the field, each step also carries every stat's average as [side, slot].
        means = {k: v.mean(2).round(3) for k, v in box_score(game, log).items()} if game.cast else None
        return {"name": name, "score": game.score.mean(1).tolist(), "players": means}

    named = [(game_id, home, away)]
    steps = [step("two average teams", {"passes": np.zeros(2)}), step("team strength and style", shifts[0]), step("today's players", shifts[0], models.cast(view, named, step_sims, seed))] if step_sims else []
    cast = models.cast(view, named, sims, seed)
    game, log = run(sims, shifts[0], cast)
    return Projection(g, at, game, log, cast, box_score(game, log), steps)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("game_id")
    ap.add_argument("--at")
    ap.add_argument("--sims", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    p = project(Store(), a.game_id, a.at, a.sims, a.seed)
    g, at, game = p.info, p.at, p.game
    m, t = game.score[0] - game.score[1], game.score.sum(0)
    q = lambda x: " to ".join(f"{v:.0f}" for v in pl.Series(x).to_frame("x").select(pl.col("x").quantile(0.1).alias("a"), pl.col("x").quantile(0.9).alias("b")).row(0))
    print(f"{g['away_team']} at {g['home_team']}, as of {iso(at)}, {a.sims} sims, seed {a.seed}")
    print(f"{g['home_team']} win {100 * (m > 0).mean():.0f}%, {g['away_team']} win {100 * (m < 0).mean():.0f}%, tie {100 * (m == 0).mean():.1f}%")
    print(f"average score {g['home_team']} {game.score[0].mean():.1f}, {g['away_team']} {game.score[1].mean():.1f}; 80% range: margin {q(m)}, total {q(t)}")
    print("average score, home and away: " + ", ".join(f"{s['name']} {s['score'][0]:.1f}-{s['score'][1]:.1f}" for s in p.steps))
    shown = {"pass_att": "attempts", "pass_yards": "passing yards", "carries": "carries", "rush_yards": "rushing yards", "receptions": "catches", "rec_yards": "receiving yards"}
    for side, team in enumerate((g["home_team"], g["away_team"])):
        print(f"\n{team}, median with 80% range")
        for slot, r in enumerate(p.cast.players[0][side]):
            low, mid, high = np.quantile(p.box["snaps"][side, slot], [0.1, 0.5, 0.9])
            if mid < 10:
                continue
            line = [f"{label} {m:.0f} ({a:.0f}-{b:.0f})" for stat, label in shown.items() for a, m, b in [np.quantile(p.box[stat][side, slot], [0.1, 0.5, 0.9])] if b >= 2]
            print(f"  {r['full_name']}, {r['group']}: snaps {mid:.0f} ({low:.0f}-{high:.0f}), " + ", ".join(line) + (f". {'. '.join(r['reasons'])}" if r["reasons"] else ""))
