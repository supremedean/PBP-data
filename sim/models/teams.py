"""How each team differs from the league average, step by step of a play.

Every league model predicts each play. What is left over, added up by game, says whether an offense or defense does more or
less of something than the situation calls for. A ridge regression splits that between the two teams and home field,
with older games counting less. All effects are shifts on the logit scale, so the engine can add them straight in.
"""
import json
from pathlib import Path

import numpy as np
import polars as pl

from . import league as lg
from . import situation as sit
from .tables import Q

SETTINGS = Path(__file__).resolve().parents[1] / "params" / "teams.json"
WHAT = {"passes": "pass or run", "sack": "sack", "scramble": "scramble", "air": "throw depth", "intercept": "interception", "complete": "completion", "after_catch": "yards after catch", "run_yards": "run yards",
        "go": "going for it on fourth down", "pace": "seconds between snaps", "flag": "penalties"}


def rank(tab, code, value):
    """Where each value sits in its league distribution, 0 to 1, taking the middle of ties."""
    out = np.empty(len(value))
    for c in np.unique(code):
        m = code == c
        out[m] = (np.searchsorted(tab[c], value[m], "left") + np.searchsorted(tab[c], value[m], "right")) / (2 * Q)
    return out


def surplus(plays, p):
    """For each model, its plays with `r`, the surplus over the league, and `w`, how much evidence each play holds."""
    # A scramble is listed under the runner only.
    plays = plays.with_columns(pl.when(pl.col("qb_scramble") == 1).then(pl.coalesce("passer_player_id", "rusher_player_id")).otherwise("passer_player_id").alias("passer_player_id"))
    sub, out = lg.subsets(lg.label(plays)), {}

    def add(name, d, r, w):
        out[name] = d.select("game_id", "posteam", "defteam", "passer_player_id", "rusher_player_id", "receiver_player_id").with_columns(pl.Series("r", np.asarray(r, float)), pl.Series("w", np.broadcast_to(np.asarray(w, float), len(d)).copy()))

    def yes_no(name, d, chance, hit):
        add(name, d, hit.cast(pl.Float64).fill_null(0).to_numpy() - chance, chance * (1 - chance))

    def spread(name, d, tab, code, value):
        # Score and information for a shift of a logistic variable, which is what tilting a quantile table does.
        add(name, d, 2 * rank(tab, code, value) - 1, 1 / 3)

    yes_no("passes", sub["called"], p.passes.predict(*lg.play_keys(sub["called"])), sub["called"]["pass"])
    yes_no("sack", sub["drop"], p.sack.predict(*lg.drop_keys(sub["drop"])), sub["drop"]["sack"])
    yes_no("scramble", sub["upright"], p.scramble.predict(*lg.drop_keys(sub["upright"])), sub["upright"]["qb_scramble"])
    aimed, unpicked, caught, run, fourth, moving = (sub[k] for k in ("aimed", "unpicked", "caught", "run", "fourth", "moving"))
    spread("air", aimed, p.air, lg.air_cell(aimed), aimed["air_yards"].to_numpy())
    yes_no("intercept", aimed, p.intercept.predict(*lg.throw_keys(aimed)), aimed["interception"])
    yes_no("complete", unpicked, p.complete.predict(*lg.throw_keys(unpicked)), unpicked["complete_pass"])

    def gains(name, d, tab, code, value, room, scored):
        # A touchdown only shows the least the play would have gained, so its score depends on how rare getting that far is.
        reach = np.empty(len(d))
        for c in np.unique(code):
            m = code == c
            reach[m] = np.searchsorted(tab[c], room[m], "left") / Q
        add(name, d, np.where(scored, reach, 2 * rank(tab, code, value) - 1), 1 / 3)

    yl, air, gain = lg.arrays(caught, "yl", "air_yards", "yards_gained")
    gains("after_catch", caught, p.after_catch, lg.catch_code(air, yl - air), gain - air, yl - air, gain >= yl)
    yl, togo, gain = lg.arrays(run, "yl", "togo", "yards_gained")
    gains("run_yards", run, p.run_yards, lg.run_code(yl, togo), gain, yl, gain >= yl)
    cell = sit.fourth(*lg.arrays(fourth, "qtr", "clock", "diff", "togo", "yl"))
    chance = np.clip(1 - p.fourth_punt[cell] - p.fourth_field_goal[cell], 0.001, 0.999)
    yes_no("go", fourth, chance, fourth["play_type"].is_in(["pass", "run"]))
    moving = moving.filter(~pl.col("used_off") & ~pl.col("used_def"))
    spread("pace", moving, p.dt, lg.moving_code(moving), moving["dt"].to_numpy())
    normal = sub["normal"]
    yes_no("flag", normal, p.flag[lg.flag_code(normal)], (normal["play_type"] == "no_play") & (normal["penalty"] == 1))
    return out


def leftovers(plays, p):
    """The surplus added up by game and offense: columns r_<model> and w_<model>."""
    keys = ["game_id", "posteam", "defteam"]
    out = plays.filter(pl.col("posteam").is_not_null()).group_by(keys).agg(pl.col("season").first(), pl.col("week").first(), pl.col("kickoff").first(), pl.col("home_team").first())
    for name, d in surplus(plays, p).items():
        out = out.join(d.group_by(keys).agg(pl.col("r").sum().alias(f"r_{name}"), pl.col("w").sum().alias(f"w_{name}")), on=keys, how="left")
    return out.with_columns(pl.col("^[rw]_.*$").fill_null(0.0)).sort("kickoff", "game_id", "posteam")


class Effects:
    """Regression set-up shared by every model: who played, where, and how long ago."""

    def __init__(self, rows):
        self.rows = rows
        self.teams = sorted(set(rows["posteam"]) | set(rows["defteam"]))
        index = {t: i for i, t in enumerate(self.teams)}
        self.off, self.dfn = (np.array([index[t] for t in rows[c]]) for c in ("posteam", "defteam"))
        self.home = np.where(rows["posteam"] == rows["home_team"], 0.5, -0.5)
        self.season = rows["season"].to_numpy()
        self.when = rows["kickoff"].dt.epoch("s").to_numpy() / (7 * 86400)

    def fit(self, name, at, season, half_life, carry, off_plays, def_plays):
        """Offense and defense shifts per team, then home field and the league's own drift.

        carry is how much a game keeps of its weight for each off-season since. off_plays and def_plays set the pull toward
        average, in units of evidence. None leaves that side out.
        """
        past = self.when < at
        weight = 0.5 ** ((at - self.when[past]) / half_life) * carry ** (season - self.season[past])
        r, w = self.rows[f"r_{name}"].to_numpy()[past] * weight, self.rows[f"w_{name}"].to_numpy()[past] * weight
        k = len(self.teams)
        cols = [(self.off[past], np.ones(past.sum())), (k + self.dfn[past], np.ones(past.sum())), (np.full(past.sum(), 2 * k), self.home[past]), (np.full(past.sum(), 2 * k + 1), np.ones(past.sum()))]
        a, b = np.zeros((2 * k + 2) ** 2), np.zeros(2 * k + 2)
        for i, x in cols:
            b += np.bincount(i, r * x, minlength=2 * k + 2)
            for j, y in cols:
                a += np.bincount(i * (2 * k + 2) + j, w * x * y, minlength=(2 * k + 2) ** 2)
        big = 1e9
        penalty = np.r_[np.full(k, big if off_plays is None else off_plays), np.full(k, big if def_plays is None else def_plays), 20.0, 5.0]
        beta = np.linalg.solve(a.reshape(2 * k + 2, -1) + np.diag(penalty), b)
        return beta[:k], beta[k:2 * k], beta[2 * k], beta[2 * k + 1]


def team_effects(plays, league, at, season):
    """Every shift the engine needs, from plays public at `at`."""
    settings = json.loads(SETTINGS.read_text())
    e = Effects(leftovers(plays, league))
    when, out = at.timestamp() / (7 * 86400), {}
    for name, s in settings.items():
        off, dfn, home, drift = e.fit(name, when, season, s["half_life"], s["carry"], s["off"], s["def"])
        out[name] = {"off": dict(zip(e.teams, off)), "def": dict(zip(e.teams, dfn)), "home": home, "drift": drift}
    return out


def matchup(effects, home, away, neutral=False):
    """Shifts for one game: name -> [home offense, away offense]."""
    out = {}
    for name, e in effects.items():
        h = 0 if neutral else e["home"] / 2
        out[name] = np.array([e["drift"] + e["off"].get(home, 0) + e["def"].get(away, 0) + h, e["drift"] + e["off"].get(away, 0) + e["def"].get(home, 0) - h])
    return out
