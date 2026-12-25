"""Overall team strength: how many points each side should be expected to score, and how to make the engine agree.

The play-by-play effects in teams.py are each pulled hard toward average, so on their own they rate teams too close together.
Points scored and allowed say more about overall quality. This rates teams on points, then moves every quality-related
shift together, in the mix that separates good offenses from bad ones, until the simulated scores match.
"""
import numpy as np
import polars as pl

from ..engine.game import Game
from .teams import Effects

# Fitted on 2021 to 2023 by sim.backtest.tune, and checked on later seasons.
HALF_LIFE, CARRY, OFF_GAMES, DEF_GAMES = 30, 0.8, 8, 24
MARGIN_SCALE, TOTAL_SCALE = 1.44, 0.88
# Shift per point of team quality for each model.
QUALITY = {"sack": -0.030, "intercept": -0.036, "complete": 0.020, "after_catch": 0.016, "run_yards": 0.0165, "air": 0.007}
RESPONSE = 0.5  # points gained per unit of quality, roughly; the search corrects it


def scored(plays):
    """One row per game and team with its final points."""
    g = plays.group_by("game_id").agg(pl.col("season").first(), pl.col("week").first(), pl.col("kickoff").first(), pl.col("home_team").first(), pl.col("away_team").first(), pl.col("home_score").first(), pl.col("away_score").first())
    side = lambda a, b, y: g.select("game_id", "season", "week", "kickoff", "home_team", pl.col(a).alias("posteam"), pl.col(b).alias("defteam"), pl.col(y).cast(pl.Float64).alias("points"))
    return pl.concat([side("home_team", "away_team", "home_score"), side("away_team", "home_team", "away_score")]).sort("kickoff", "game_id", "posteam")


class Strength:
    def __init__(self, rows):
        self.mean = rows["points"].mean()
        self.model = Effects(rows.with_columns((pl.col("points") - self.mean).alias("r_points"), pl.lit(1.0).alias("w_points")))

    def rate(self, at, season):
        off, dfn, home, drift = self.model.fit("points", at.timestamp() / (7 * 86400), season, HALF_LIFE, CARRY, OFF_GAMES, DEF_GAMES)
        self.off, self.dfn, self.home, self.level = dict(zip(self.model.teams, off)), dict(zip(self.model.teams, dfn)), home, self.mean + drift
        return self

    def expect(self, home, away, neutral=False):
        """Expected points for the home and away team."""
        h, a = self.off.get(home, 0) + self.dfn.get(away, 0), self.off.get(away, 0) + self.dfn.get(home, 0)
        margin, total = MARGIN_SCALE * (h - a) + (0 if neutral else self.home), 2 * self.level + TOTAL_SCALE * (h + a)
        return (total + margin) / 2, (total - margin) / 2


def anchor(league, shifts, targets, sims=2000, seed=0, rounds=3, cast=None):
    """Adds the quality shifts that bring simulated points to the targets. One entry in each list per game.

    Games are simulated side by side, which is much faster than one at a time. Returns new shifts and the quality added.
    With `cast` (made for `sims` copies of the same games), the target holds with those players on the field.
    """
    n, targets = len(shifts), np.asarray(targets, float).T
    names, q = sorted(set(QUALITY).union(*shifts)), np.zeros((2, n))
    base = {k: np.stack([s.get(k, np.zeros(2)) for s in shifts], 1) for k in names}
    for r in range(rounds):
        now = {k: base[k] + QUALITY.get(k, 0) * q for k in names}
        g = Game(league, sims * n, seed + r, shifts={k: np.repeat(v, sims, 1) for k, v in now.items()}, cast=cast)
        g.play()
        q = np.clip(q + (targets - g.score.reshape(2, n, sims).mean(2)) / RESPONSE * (1 if r == 0 else 0.7), -25, 25)
    return [{k: base[k][:, j] + QUALITY.get(k, 0) * q[:, j] for k in names} for j in range(n)], q.T
