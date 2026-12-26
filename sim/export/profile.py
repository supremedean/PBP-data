"""How each team has played this season: what its offense leans on, who gets the ball, and what its defense does and gives up.
Only the game page reads this, never the model: in our tests, matching one team's style against the other's, and what a defense
gives up to each position, did not improve projections (see "Scheme matchups" in sim/REPORTS.md).
"""
import polars as pl

from ..features.team import scrimmage
from .out import unavailable

LEAST_GAMES = 3      # finished games before a profile says anything
LATELY = 4           # games in the "lately" column
CLOSE = (.2, .8)     # win chance between these, so big leads don't pass for style
DEEP = 20            # air yards of a deep throw
MOST = {"targets": 4, "carries": 2}
LEAST_SHARE = .08
c = pl.col

# What the page shows, in its order: numbers of the offense, then of the defense. All are plain season totals or shares, not adjusted for opponents.
OFFENSE = ("points", "pass_share", "pace", "pass_yards", "run_yards", "deep", "play_action", "sacked")
DEFENSE = ("points", "pass_yards", "run_yards", "deep", "blitz", "sacks", "to_WR", "to_TE", "to_RB")


def rate(what, on):
    return what.cast(pl.Float64).filter(on & what.is_not_null()).mean()


def tempo(plays):
    """Seconds from one snap to the next with the clock running and the game close."""
    half = pl.when(c("qtr") <= 2).then(1).otherwise(2)
    keys = ["game_id", "posteam", "drive"]
    d = plays.with_columns(half.alias("half")).sort("game_id", "order_sequence").with_columns(
        (c("game_seconds_remaining") - c("game_seconds_remaining").shift(-1).over(keys)).alias("gap"), (c("half").shift(-1).over(keys) == c("half")).alias("same"),
        *[(c(k) == c(k).shift(-1).over(keys)).alias(f"kept_{k}") for k in ("home_timeouts_remaining", "away_timeouts_remaining")])
    stopped = (c("complete_pass") == 0) & (c("pass") == 1) & (c("sack") == 0) & (c("qb_scramble") == 0)
    d = d.filter(c("close") & c("same") & ~stopped & (c("out_of_bounds").fill_null(0) == 0) & c("kept_home_timeouts_remaining") & c("kept_away_timeouts_remaining") & c("gap").is_between(5, 60))
    return d.group_by(c("posteam").alias("team")).agg(c("gap").mean().alias("pace"))


def numbers(view, season, weeks=None):
    """One row per team, columns off_* and def_*, over its finished games this season."""
    plays = scrimmage(view.read("plays").filter(c("season") == season))
    done = view.latest("results", ["game_id"]).filter(c("season") == season)
    if weeks:
        plays, done = plays.filter(c("week").is_between(*weeks)), done.filter(c("week").is_between(*weeks))
    plays = plays.with_columns((c("wp").is_between(*CLOSE) & (c("half_seconds_remaining") > 120) & (c("qtr") <= 4)).alias("close"))
    plays = plays.join(view.read("ftn").select("game_id", "play_id", "is_play_action", "n_blitzers").unique(["game_id", "play_id"]), on=["game_id", "play_id"], how="left")
    drop, throw = c("pass") == 1, (c("pass") == 1) & c("air_yards").is_not_null()
    both = lambda side, p, sack: plays.group_by(c(side).alias("team")).agg(
        rate(c("yards_gained"), drop).alias(f"{p}_pass_yards"), rate(c("yards_gained"), ~drop).alias(f"{p}_run_yards"), rate(c("air_yards") >= DEEP, throw).alias(f"{p}_deep"), rate(c("sack"), drop).alias(f"{p}_{sack}"),
        *([rate(drop, c("close")).alias("off_pass_share"), rate(c("is_play_action"), drop).alias("off_play_action")] if p == "off" else [rate(c("n_blitzers") > 0, drop & c("n_blitzers").is_not_null()).alias("def_blitz")]))
    score = pl.concat([done.select(c(f"{a}_team").alias("team"), c(f"{a}_score").alias("for"), c(f"{b}_score").alias("against")) for a, b in (("home", "away"), ("away", "home"))])
    out = score.group_by("team").agg(pl.len().alias("games"), c("for").mean().alias("off_points"), c("against").mean().alias("def_points"))
    out = out.join(both("posteam", "off", "sacked"), on="team", how="left").join(both("defteam", "def", "sacks"), on="team", how="left").join(tempo(plays).rename({"pace": "off_pace"}), on="team", how="left")
    return out.join(allowed(view, done), on="team", how="left").sort("team")


def allowed(view, done):
    """Receiving yards a game each defense gave up to each position."""
    spot = view.latest("rosters", ["game_id", "gsis_id"]).select("game_id", "gsis_id", c("position").replace({"FB": "RB", "HB": "RB"}))
    d = view.read("player_week").join(done.select("game_id"), on="game_id", how="semi").join(spot, on=["game_id", "gsis_id"], how="left")
    yards = lambda p: (c("receiving_yards").cast(pl.Float64).fill_null(0).filter(c("position") == p).sum() / c("game_id").n_unique()).alias(f"def_to_{p}")
    return d.group_by(c("opp").alias("team")).agg(yards("WR"), yards("TE"), yards("RB"))


def ranked(table, team):
    """{"offense": {stat: [value, place, league average]}, "defense": ...}. Place 1 has the highest value of all teams."""
    out, row = {}, table.filter(c("team") == team).row(0, named=True)
    for side, p, names in (("offense", "off", OFFENSE), ("defense", "def", DEFENSE)):
        out[side] = {}
        for k in names:
            all_, v = table[f"{p}_{k}"].drop_nulls(), row[f"{p}_{k}"]
            if v is not None and all_.is_finite().all():
                out[side][k] = [round(v, 4), 1 + int((all_ > v).sum()), round(all_.mean(), 4)]
    return out


def ball(view, game, team, games, gone=()):
    """Who has had the ball, among players on the roster for this game: share of the team's targets or carries in the games he played."""
    here = view.latest("rosters", ["game_id", "gsis_id"]).filter((c("game_id") == game["game_id"]) & (c("team") == team) & (c("status") != "CUT")).select("gsis_id", c("full_name").alias("name"), "position")
    stats = view.read("player_week").filter(c("team") == team).join(games.select("game_id", "kickoff"), on="game_id", how="semi").select("game_id", "gsis_id", *[c(k).cast(pl.Float64).fill_null(0) for k in MOST])
    totals = stats.group_by("game_id").agg(*[c(k).sum().alias(f"team_{k}") for k in MOST])
    snaps = view.read("snaps").filter((c("team") == team) & (c("offense_snaps") > 0)).join(games.select("game_id"), on="game_id", how="semi").select("game_id", "gsis_id")
    # Snaps come out later than stats, so a game played shows up in either.
    played = pl.concat([snaps, stats.filter((c("targets") > 0) | (c("carries") > 0)).select("game_id", "gsis_id")]).unique().join(here, on="gsis_id")
    d = played.join(stats, on=["game_id", "gsis_id"], how="left").with_columns(c(list(MOST)).fill_null(0)).join(totals, on="game_id")
    late, out = games.sort("kickoff").tail(LATELY)["game_id"].to_list(), {}
    for k, most in MOST.items():
        share = lambda on: c(k).filter(on).sum() / c(f"team_{k}").filter(on).sum()
        recent = c("game_id").is_in(late)
        x = d.group_by("gsis_id").agg(c("name").first(), c("position").first(), pl.len().alias("games"), recent.sum().alias("late"), share(pl.lit(True)).alias("share"), share(recent).alias("recent"))
        x = x.filter((c("games") >= 2) & (c("share") >= LEAST_SHARE)).sort(["share", "gsis_id"], descending=[True, False]).head(most)
        out[k] = [{"id": r["gsis_id"], "name": r["name"], "pos": r["position"], "out": r["gsis_id"] in gone, "games": r["games"], "share": round(r["share"], 3), "recent": round(r["recent"], 3) if r["late"] else None} for r in x.iter_rows(named=True)]
    return out


def starters(view, games, team):
    """{quarterback: games he started}."""
    qb = view.latest("gameday", ["game_id"]).join(games, on="game_id", how="semi").select(pl.when(c("game_id").is_in(games.filter(c("home_team") == team)["game_id"].to_list())).then("home_qb_id").otherwise("away_qb_id").alias("qb")).drop_nulls()
    return dict(qb.group_by("qb").len().sort("qb").iter_rows())


def build(view, game):
    """The `profile` part of a game file, or None early in a season."""
    done = view.latest("results", ["game_id"]).filter((c("season") == game["season"]) & (c("game_id") != game["game_id"]))
    mine = {w: done.filter((c("home_team") == game[f"{w}_team"]) | (c("away_team") == game[f"{w}_team"])) for w in ("home", "away")}
    if min(len(g) for g in mine.values()) < LEAST_GAMES:
        return None
    table, out = numbers(view, game["season"]), {"teams": 0, "lately": LATELY}
    out["teams"] = len(table)
    for w, games in mine.items():
        team = game[f"{w}_team"]
        out[w] = {"games": len(games), **ranked(table, team), "ball": ball(view, game, team, games, set(unavailable(view, game["game_id"], team)[0]["gsis_id"])), "starts": starters(view, games, team)}
    return out
