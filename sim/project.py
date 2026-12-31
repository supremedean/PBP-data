"""Simulates one game from what is public right now.

    python -m sim.project 2026_17_BUF_NE [--at 2026-12-26T12:00Z] [--sims 10000] [--seed 0]

Teams, players, weather and the betting line. Add --no-market to leave the line out.
"""
import argparse
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import polars as pl

from .calibrate.market import blend
from .engine.cast import Cast, box_score, distributions
from .engine.game import Game
from .features.context import market
from .ingest.store import Store
from .models import absent
from .models.conditions import Model as Conditions
from .models.handicap import Handicap
from .models.league import SEASONS, League, fit
from .models.players import player_effects
from .models.strength import Strength, anchor, scored
from .models.teams import matchup, team_effects
from .models.usage import Usage
from .timeutil import UTC, iso, pregame, utc


class Models:
    """Everything fitted at one moment, shared by all games projected then."""

    def __init__(self, view, season):
        every = view.read("plays")
        self.league = League(fit(every, view.at))  # picks its own seasons; overtime needs more of them
        plays = every.filter(pl.col("season") >= season - SEASONS)
        self.effects = team_effects(plays.filter(pl.col("season") > season - SEASONS), self.league, view.at, season)
        self.plays, self.season = plays.filter(pl.col("season") > season - SEASONS), season
        self.strength = Strength(scored(view.read("plays"))).rate(view.at, season)
        self.handicap = Handicap(view, season, self.strength)

    def shifts(self, games, seed=0):
        """games: (home, away, neutral) for each. Returns their shifts and target points."""
        targets = [self.strength.expect(*g) for g in games]
        return anchor(self.league, [matchup(self.effects, *g) for g in games], targets, seed=seed)[0], targets


    def lineups(self, view):
        """What Cast needs to put players on the field, as they look in `view`, which may be newer than the team fit."""
        usage = Usage(view, self.season)
        return usage, *player_effects(self.plays, self.league, self.effects, view.at, dict(usage.everyone.iter_rows()))

    def prepare(self, view, games, sims, seed=0, use_market=True, steady=None):
        """Everything Game needs for schedule rows `games`, played side by side with `sims` copies of each.

        Our own rating covers strength, then weather, missing linemen and defenders, and players are added. Where a betting line is public, the engine is then
        aimed at the line with weather and players already in, because the line contains them too. A game without one is aimed at our own spread
        (models/handicap.py) in the same way, and keeps the total the engine gives it.
        """
        pairs = [(g["home_team"], g["away_team"], g["location"] == "Neutral") for g in games]
        named = [(g["game_id"], *p[:2]) for g, p in zip(games, pairs)]
        own, targets = self.shifts(pairs, seed + 1)
        lineups, weather = self.lineups(view), Conditions()
        air = [weather.project(view, g, sims, seed + j) for j, g in enumerate(games)]
        gone = [absent.shifts(view, g) for g in games]  # linemen and defensive starters who are out
        names = sorted(set(own[0]).union(*(c.mean for c in air), *gone))
        zero = np.zeros(2)
        base = [{k: s.get(k, zero) + c.mean.get(k, zero) + a.get(k, zero) for k in names} for s, c, a in zip(own, air, gone)]
        lines = [market(view, g["game_id"]) for g in games]
        priced = [j for j, m in enumerate(lines) if use_market and m["source"] != "none"]
        final, spreads = list(base), [None] * len(games)
        for some, own_line in ((priced, False), ([j for j in range(len(games)) if j not in priced], True)):
            if not some:
                continue
            few = Cast(*lineups, [named[j] for j in some], ANCHOR_SIMS, seed + 2)
            if own_line:
                aim = self.own_spread(view, [games[j] for j in some], [base[j] for j in some], few, seed + 3)
                for j, (h, a) in zip(some, aim):
                    spreads[j] = h - a
            else:
                aim = [blend(targets[j], lines[j]) for j in some]
            found, _ = anchor(self.league, [base[j] for j in some], aim, ANCHOR_SIMS, seed + 2, cast=few)
            for j, s in zip(some, found):
                final[j] = s
        spread = lambda each: {k: np.concatenate([np.repeat(s[k][:, None], sims, 1) + (c.shifts[k] - c.mean[k][:, None] if k in c.shifts else 0) for s, c in zip(each, air)], 1) for k in names}
        return Setup(own, base, spread(final), Cast(*lineups, named, sims, seed, steady), lineups, named, air, [m if j in priced else None for j, m in enumerate(lines)], targets, spreads)

    def own_spread(self, view, games, shifts, cast, seed):
        """Points to aim games without a betting line at: our own spread around the total the engine gives with these shifts and players."""
        n, gone = len(games), self.handicap.missing(view, games)
        play = Game(self.league, ANCHOR_SIMS * n, seed, shifts={k: np.repeat(np.stack([s.get(k, np.zeros(2)) for s in shifts], 1), ANCHOR_SIMS, 1) for k in set().union(*shifts)}, cast=cast)
        play.play()
        totals, out = play.score.sum(0).reshape(n, ANCHOR_SIMS).mean(1), []
        for j, (g, total) in enumerate(zip(games, totals)):
            points = lambda s, w: self.handicap.with_passers(g[f"{w}_team"], [(r["gsis_id"], r["p_active"]) for r in cast.players[j][s] if r["group"] == "QB"], gone[g["game_id"], g[f"{w}_team"]], g["week"])
            margin = (0 if g["location"] == "Neutral" else self.handicap.params["home"]) + points(0, "home") - points(1, "away")
            out.append(((total + margin) / 2, (total - margin) / 2))
        return out


ANCHOR_SIMS = 2000


@dataclass
class Setup:
    own: list        # shifts from team strength and style, per game
    outside: list    # the same with the average weather and missing linemen and defenders added
    shifts: dict     # what the final simulation uses, one column per sim
    cast: Cast
    lineups: tuple
    named: list
    weather: list
    lines: list      # the betting line used, or None
    targets: list    # points by our own rating
    spreads: list    # home margin the engine was aimed at where there is no line, or None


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
    weather: dict
    line: dict | None
    league: League
    usage: Usage
    shifts: dict     # what the final simulation used, before each sim's own form

    def distributions(self):
        g = self.info
        return distributions(self.cast, self.box, [(g["game_id"], g["home_team"], g["away_team"])], self.at)


def project(store, game_id, at=None, sims=10_000, seed=0, step_sims=2000, use_market=True, models=None):
    """models saves fitting again when several games are projected from the same moment. They must not be fitted later than `at`."""
    row = store.table("schedule").filter(pl.col("game_id") == game_id)
    if not len(row):
        raise KeyError(f"{game_id} is not on the schedule")
    at = utc(at) if at else min(pregame(row["kickoff"][0]), datetime.now(UTC))
    view = store.view(at)
    g = view.read("schedule").filter(pl.col("game_id") == game_id).row(0, named=True)
    if at >= g["kickoff"]:
        raise ValueError(f"{game_id}: {iso(at)} is not before kickoff {iso(g['kickoff'])}")
    models = models or Models(view, g["season"])
    playoff, s = g["game_type"] != "REG", models.prepare(view, [g], sims, seed, use_market)

    def step(name, shifts, cast=None):
        game = Game(models.league, step_sims, seed, playoff, shifts, cast)
        log = game.play()
        # With players on the field, each step also carries every stat's average as [side, slot].
        means = {k: v.mean(2).round(3) for k, v in box_score(game, log).items()} if cast else None
        return {"name": name, "score": game.score.mean(1).tolist(), "players": means}

    steps = []
    if step_sims:
        few = Cast(*s.lineups, s.named, step_sims, seed)
        steps = [step("two average teams", {"passes": np.zeros(2)}), step("team strength and style", s.own[0]), step("weather, rest and missing linemen or defenders", s.outside[0]), step("today's players", s.outside[0], few)]
        if s.lines[0]:
            steps.append(step("the betting line", {k: v.mean(1) for k, v in s.shifts.items()}, few))
        else:
            steps.append(step("our own spread", {k: v.mean(1) for k, v in s.shifts.items()}, few))
    game = Game(models.league, sims, seed, playoff, s.shifts, s.cast)
    log = game.play()
    return Projection(g, at, game, log, s.cast, box_score(game, log), steps, s.weather[0].used, s.lines[0], models.league, s.lineups[0], s.shifts)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("game_id")
    ap.add_argument("--at")
    ap.add_argument("--sims", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-market", action="store_true")
    a = ap.parse_args()
    p = project(Store(), a.game_id, a.at, a.sims, a.seed, use_market=not a.no_market)
    g, at, game = p.info, p.at, p.game
    m, t = game.score[0] - game.score[1], game.score.sum(0)
    q = lambda x: " to ".join(f"{v:.0f}" for v in pl.Series(x).to_frame("x").select(pl.col("x").quantile(0.1).alias("a"), pl.col("x").quantile(0.9).alias("b")).row(0))
    print(f"{g['away_team']} at {g['home_team']}, as of {iso(at)}, {a.sims} sims, seed {a.seed}")
    print(f"{g['home_team']} win {100 * (m > 0).mean():.0f}%, {g['away_team']} win {100 * (m < 0).mean():.0f}%, tie {100 * (m == 0).mean():.1f}%")
    print(f"average score {g['home_team']} {game.score[0].mean():.1f}, {g['away_team']} {game.score[1].mean():.1f}; 80% range: margin {q(m)}, total {q(t)}")
    print("average score, home and away: " + ", ".join(f"{s['name']} {s['score'][0]:.1f}-{s['score'][1]:.1f}" for s in p.steps))
    print("weather", p.weather, "| line", p.line and {k: p.line[k] for k in ("home_by", "total", "as_of")})
    shown = {"pass_att": "attempts", "pass_yards": "passing yards", "carries": "carries", "rush_yards": "rushing yards", "receptions": "catches", "rec_yards": "receiving yards"}
    for side, team in enumerate((g["home_team"], g["away_team"])):
        print(f"\n{team}, median with 80% range")
        for slot, r in enumerate(p.cast.players[0][side]):
            low, mid, high = np.quantile(p.box["snaps"][side, slot], [0.1, 0.5, 0.9])
            if mid < 10:
                continue
            line = [f"{label} {m:.0f} ({a:.0f}-{b:.0f})" for stat, label in shown.items() for a, m, b in [np.quantile(p.box[stat][side, slot], [0.1, 0.5, 0.9])] if b >= 2]
            print(f"  {r['full_name']}, {r['group']}: snaps {mid:.0f} ({low:.0f}-{high:.0f}), " + ", ".join(line) + (f". {'. '.join(r['reasons'])}" if r["reasons"] else ""))
