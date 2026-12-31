"""The spread we would post without looking at a book: one number of points per team, from how it has played, who starts at quarterback and who is missing.

    margin = home field + points(home team) - points(away team)

strength.py rates teams on points alone. Bookmakers also look at how well a team plays from snap to snap, rate the
quarterback apart from his team, and take points off for absent starters. How much each of those is worth was learned from the closing lines of past
seasons (sim/backtest/handicap.py, params/handicap.json). The line of the game itself is never read, nor any other line of a season under way.
"""
import json
from datetime import timedelta
from pathlib import Path

import numpy as np
import polars as pl

from ..features.absent import AWAY, statuses
from ..features.context import LINE
from .teams import Effects

PATH = Path(__file__).resolve().parents[1] / "params" / "handicap.json"
CAP = 3                      # most a single play counts for, in expected points
EVEN = 60                    # snaps in an even game
SEASONS = 3                  # seasons before this one that count
QB_FIT = (30, .8, 16, 24, 32)  # half-life in weeks, weight kept per off-season, games of pull toward average for offense, defense and quarterback
FORM_FIT = (8, .5, 6, 12)    # the same without a quarterback: the last two months
GREEN = 12                   # starts after which most of a new quarterback's learning is done
LOOK_BACK, PART = 9, .25     # games that say who usually plays, and the share of the snaps that makes someone count
UNITS = {"OL": "line", "WR": "receivers", "DL": "defense", "LB": "defense", "DB": "defense"}
NAMES = ("quarterback_play", "points", "form", "backup", "line", "receivers", "defense", "new_quarterback", "bye")


def games_played(view):
    """One row per finished game and team: snaps, capped points added, and the quarterback who started."""
    p = view.read("plays").filter(pl.col("posteam").is_not_null() & pl.col("epa").is_not_null() & ((pl.col("pass") == 1) | (pl.col("rush") == 1)) & (pl.col("two_point_attempt").fill_null(0) == 0) & pl.col("play_type").is_in(["pass", "run"]))
    d = p.group_by("game_id", "posteam", "defteam").agg(pl.col("season", "week", "kickoff", "home_team").first(), pl.len().alias("n"), pl.col("epa").cast(pl.Float64).clip(-CAP, CAP).sum().alias("gain"))
    q = view.latest("gameday", ["game_id"]).select("game_id", "home_qb_id", "away_qb_id")
    d = d.join(q, on="game_id", how="left").with_columns(pl.when(pl.col("posteam") == pl.col("home_team")).then("home_qb_id").otherwise("away_qb_id").alias("qb"))
    # Sums over several threads can differ in the last digit from run to run.
    return d.with_columns(pl.col("gain").round(9)).sort("kickoff", "game_id", "posteam")


class Passers:
    """Ridge regression of capped points added on offense, defense, quarterback and his experience."""

    def __init__(self, rows, at, season):
        half_life, carry, off, dfn, qb = QB_FIT
        starts = rows.with_columns((pl.col("game_id").cum_count().over("qb") - 1).alias("starts"))
        veterans = set(rows.filter(pl.col("season") == rows["season"].min())["qb"])
        self.starts, self.veterans = dict(rows.group_by("qb").len().iter_rows()), veterans
        d = starts.filter((pl.col("season") >= season - SEASONS) & pl.col("qb").is_not_null())
        e = Effects(d)
        qbs = sorted(set(d["qb"]))
        place, k, n = {q: i for i, q in enumerate(qbs)}, len(e.teams), len(d)
        green = np.array([0 if q in veterans else np.exp(-s / GREEN) for q, s in d.select("qb", "starts").iter_rows()])
        x, r = np.zeros((n, 2 * k + 3 + len(qbs))), np.arange(n)
        x[r, e.off] = x[r, k + e.dfn] = x[:, 2 * k + 1] = 1
        x[:, 2 * k], x[:, 2 * k + 2] = e.home, green
        x[r, 2 * k + 3 + np.array([place[q] for q in d["qb"]])] = 1
        w = .5 ** ((at - e.when) / half_life) * carry ** (season - e.season)
        y = d["gain"].to_numpy() - np.average(d["gain"].to_numpy(), weights=w)
        b = np.linalg.solve((x * w[:, None]).T @ x + np.diag(np.r_[np.full(k, off), np.full(k, dfn), 20, 5, 1, np.full(len(qbs), qb)]), (x * w[:, None]).T @ y)
        self.team = {t: float(b[i] - b[k + i]) for i, t in enumerate(e.teams)}
        self.green, self.qb = float(b[2 * k + 2]), {q: float(b[2 * k + 3 + i]) for q, i in place.items()}

    def rate(self, team, qb):
        """Capped points a game better than average, with this quarterback."""
        new = 0 if qb is None or qb in self.veterans else np.exp(-self.starts.get(qb, 0) / GREEN)
        return self.team.get(team, 0) + self.qb.get(qb, 0) + self.green * new


class Handicap:
    """Team points as of the moment of `view`. strength: models.strength.Strength, rated at the same moment."""

    def __init__(self, view, season, strength, params=None):
        self.view, self.season, self.strength = view, season, strength
        self.params = params or json.loads(PATH.read_text())
        self.rows, at = games_played(view), view.at.timestamp() / (7 * 86400)
        self.passers = Passers(self.rows, at, season)
        near = self.rows.filter(pl.col("season") >= season - SEASONS).with_columns((EVEN * pl.col("gain") / pl.col("n")).alias("y"))
        half_life, carry, off, dfn = FORM_FIT
        recent = Effects(near.with_columns((pl.col("y") - pl.col("y").mean()).alias("r_form"), pl.lit(1.0).alias("w_form")))
        o, d, *_ = recent.fit("form", at, season, half_life, carry, off, dfn)
        self.form = {t: float(a - b) for t, a, b in zip(recent.teams, o, d)}
        self.starters = {t: d.select("season", "week", "qb").rows() for (t,), d in self.rows.filter(pl.col("week") <= 18).group_by("posteam", maintain_order=True)}
        # Playoff games count as played, or a wild card winner would look as rested as the team that had the week off.
        self.weeks = {t: d["week"].to_list() for (t,), d in self.rows.filter(pl.col("season") == season).group_by("posteam", maintain_order=True)}

    def usual(self, team):
        """(the usual starter, last season's): whoever started most of the last six games, the later one if two are level."""
        most = lambda xs: max(dict.fromkeys(reversed(xs)), key=xs.count) if xs else None
        now, before = ([q for s, _, q in self.starters.get(team, []) if s == y and q] for y in (self.season, self.season - 1))
        return most(now[-6:]) or most(before[-6:]), most(before)

    def missing(self, view, games):
        """{(game, team): {unit: usual snap shares of everyone who can't play}}. games: schedule rows. view may be newer than the ratings."""
        at = pl.lit(view.at).alias("at")
        want = pl.DataFrame([(g["game_id"], g[f"{w}_team"]) for g in games for w in ("home", "away")], schema=["game_id", "team"], orient="row").with_columns(at)
        teams = want["team"].unique().to_list()
        snaps = view.read("snaps").filter(pl.col("team").is_in(teams) & (pl.col("week") <= 18)).with_columns(pl.max_horizontal("offense_pct", "defense_pct").cast(pl.Float64).alias("share"), pl.col("position").str.split("/").list.first().replace_strict(LINE, default=None, return_dtype=pl.String).alias("group"))
        last = snaps.select("team", "game_id", "kickoff").unique().sort("kickoff", "game_id").group_by("team", maintain_order=True).tail(LOOK_BACK)
        n = last.group_by("team").len()
        who = snaps.join(last.select("team", "game_id"), on=["team", "game_id"]).filter(pl.col("share") > 0).sort("kickoff").group_by("team", "gsis_id").agg(pl.col("share").sum(), pl.col("group").last()).join(n, on="team").with_columns(pl.col("share") / pl.col("len"))
        who = who.filter((pl.col("share") > PART) & pl.col("group").is_in(list(UNITS)))
        rosters = view.read("rosters").filter(pl.col("team").is_in(teams) & (pl.col("as_of") > view.at - timedelta(days=60)))
        status = statuses(rosters, want)
        told = status.select("game_id", "team").unique().with_columns(pl.lit(True).alias("told"))
        report = view.latest("injuries", ["game_id", "gsis_id"]).filter(pl.col("report_status").is_in(["Out", "Doubtful"])).select("game_id", "gsis_id", pl.lit(True).alias("ruled_out"))
        d = want.join(who, on="team").join(told, on=["game_id", "team"], how="left").join(status, on=["game_id", "team", "gsis_id"], how="left").join(report, on=["game_id", "gsis_id"], how="left")
        # Someone who is no longer on the roster is missing as well: he was cut, traded or has retired. Without any roster nobody is.
        gone = pl.col("ruled_out").fill_null(False) | pl.col("told").fill_null(False) & (pl.col("status").is_null() | pl.col("status").is_in(AWAY) | (pl.col("status") != "ACT"))
        d = d.filter(gone).with_columns(pl.col("group").replace_strict(UNITS).alias("unit")).group_by("game_id", "team", "unit").agg(pl.col("share").sum().round(9))
        out = {(g, t): {} for g, t, _ in want.iter_rows()}
        for g, t, unit, share in d.iter_rows():
            out[g, t][unit] = share
        return out

    def inputs(self, team, qb=None, gone=None, week=None):
        """What the team brings to a game, by the names in NAMES. qb: who starts, or None for the usual one. week: of the game, to see a bye."""
        usual, before = self.usual(team)
        qb, gone, r = qb or usual, gone or {}, self.strength
        played = self.weeks.get(team, [])
        return {"quarterback_play": self.passers.rate(team, qb), "points": r.off.get(team, 0) - r.dfn.get(team, 0), "form": self.form.get(team, 0), "backup": float(qb != usual),
                "line": gone.get("line", 0), "receivers": gone.get("receivers", 0), "defense": gone.get("defense", 0), "new_quarterback": float(qb != before), "bye": float(bool(played) and week is not None and week - played[-1] == 2)}

    def points(self, *team):
        """How many points better than an average team, with everything `inputs` counts."""
        return sum(self.params["points"][k] * v for k, v in self.inputs(*team).items())

    def with_passers(self, team, qbs, gone=None, week=None):
        """The same with [(quarterback, chance to be active)] in the order they would play: the backup counts for as often as he may have to start."""
        out, left = 0.0, 1.0
        for i, (qb, chance) in enumerate(qbs):
            share = left if i == len(qbs) - 1 else left * chance
            out, left = out + share * self.points(team, qb, gone, week), left - share
        return out if qbs else self.points(team, None, gone, week)

    def margin(self, home, away, neutral=False):
        """home and away: what `inputs` takes."""
        return (0 if neutral else self.params["home"]) + self.points(*home) - self.points(*away)
