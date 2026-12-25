"""How each team likes to play, on both sides of the ball, as far as anyone could know at a given moment.

Each style is a rate per play. One row per game and offense holds how far the game was from a fixed typical rate and how
many plays that rests on, so the same regression that rates teams can split a style between offense and defense:
a defense that blitzes a lot, against an offense that gets blitzed a lot.
"""
from datetime import timedelta

import polars as pl

from ..ingest import nflverse
from ..ingest.store import AS_OF
from ..models import league as lg

HOUR = timedelta(hours=1)
# Roughly the league's rate. Only a starting point: the regression finds the current level itself.
TYPICAL = {"shotgun": 0.65, "blitz": 0.24, "pressure": 0.20, "throw_time": 2.75, "play_action": 0.20, "motion": 0.50, "screen": 0.10, "box": 6.7, "man": 0.35, "two_high": 0.40}
SOURCE = {"shotgun": "plays", "blitz": "pfr", "pressure": "pfr", "throw_time": "ngs", "play_action": "ftn", "motion": "ftn", "screen": "ftn", "box": "ftn", "man": "coverage", "two_high": "coverage"}
# When each source is public, after kickoff. Coverage charting comes out once a year, so it counts from March 1.
LAG = {"plays": 12 * HOUR, "pfr": 36 * HOUR, "ngs": 36 * HOUR, "ftn": 72 * HOUR}
TWO_HIGH = ["COVER_2", "COVER_4", "COVER_6", "2_MAN"]
EXTRA = {"pfr": "pfr_advstats/advstats_week_pass_{}.parquet", "coverage": "pbp_participation/pbp_participation_{}.parquet"}
NGS = "nextgen_stats/ngs_passing.parquet"
GAME = ["game_id", "posteam", "defteam"]


def fetch(seasons, last_coverage=2025):
    """Downloads the files the main store does not hold."""
    jobs = [(nflverse.path("ngs"), NGS)] + [(nflverse.path(n, s), u.format(s)) for n, u in EXTRA.items() for s in seasons if n != "coverage" or s <= last_coverage]
    for file, url in jobs:
        if not file.exists():
            body, _ = nflverse.get(nflverse.BASE + url)
            tmp = file.with_suffix(".tmp")
            tmp.write_bytes(body)
            pl.read_parquet_schema(tmp)
            tmp.replace(file)


def rows(plays, ftn, seasons):
    """One table per source: games by offense with `r_` and `w_` for each style, and `as_of`."""
    called = lg.subsets(lg.label(plays))["called"]
    games = called.group_by(GAME).agg(pl.col("season", "week", "kickoff", "home_team").first(), (pl.col("pass") == 1).sum().cast(pl.Float64).alias("drops"))
    one = lambda e: e.cast(pl.Float64)

    def per_play(d, name, value, on=None):
        d = d.with_columns(one(value).alias("v")).filter(pl.col("v").is_not_null() & (pl.lit(True) if on is None else on))
        return d.group_by(GAME).agg((pl.col("v") - TYPICAL[name]).sum().alias(f"r_{name}"), pl.len().cast(pl.Float64).alias(f"w_{name}"))

    def gather(source, parts):
        out = games
        for p in parts:
            out = out.join(p, on=GAME, how="left")
        out = out.with_columns(pl.col("^[rw]_.*$").fill_null(0.0))
        when = pl.datetime(pl.col("season") + 1, 3, 1, time_zone="UTC") if source == "coverage" else pl.col("kickoff") + LAG[source]
        return out.with_columns(when.cast(AS_OF).alias("as_of")).sort("as_of", "game_id", "posteam")

    out = {"plays": gather("plays", [per_play(called, "shotgun", pl.col("shotgun"))])}

    pfr = pl.concat([nflverse.read("pfr", s, ["game_id", "team", "times_blitzed", "times_pressured"]) for s in seasons], how="vertical_relaxed")
    pfr = games.join(pfr.group_by("game_id", pl.col("team").alias("posteam")).agg(pl.col("times_blitzed", "times_pressured").sum()), on=["game_id", "posteam"], how="inner")
    out["pfr"] = gather("pfr", [pfr.select(*GAME, (pl.col(c) - TYPICAL[n] * pl.col("drops")).alias(f"r_{n}"), pl.col("drops").alias(f"w_{n}")) for n, c in (("blitz", "times_blitzed"), ("pressure", "times_pressured"))])

    ngs = nflverse.read("ngs", columns=["season", "week", "team_abbr", "avg_time_to_throw", "attempts"]).filter((pl.col("week") > 0) & pl.col("avg_time_to_throw").is_not_null())
    ngs = ngs.with_columns(pl.col("team_abbr").replace({"LAR": "LA"}).alias("posteam"), one(pl.col("attempts")).alias("n"))
    # Only the regular season: the two sources may number playoff weeks differently.
    ngs = ngs.filter(pl.col("week") <= 17 + (pl.col("season") > 2020)).group_by("season", "week", "posteam").agg(
        ((pl.col("avg_time_to_throw") - TYPICAL["throw_time"]) * pl.col("n")).sum().alias("r_throw_time"), pl.col("n").sum().alias("w_throw_time"))
    out["ngs"] = gather("ngs", [games.join(ngs, on=["season", "week", "posteam"], how="inner").select(*GAME, "r_throw_time", "w_throw_time")])

    f = called.join(ftn.drop("kickoff", "as_of"), on=["game_id", "play_id"], how="inner")
    drop = pl.col("pass") == 1
    out["ftn"] = gather("ftn", [per_play(f, "play_action", pl.col("is_play_action"), drop), per_play(f, "motion", pl.col("is_motion")), per_play(f, "screen", pl.col("is_screen_pass"), drop),
                                per_play(f.filter(pl.col("n_defense_box") > 0), "box", pl.col("n_defense_box"), ~drop)]).filter(pl.col("season") >= 2022)

    seen = [s for s in seasons if nflverse.path("coverage", s).exists()]
    cov = pl.concat([pl.read_parquet(nflverse.path("coverage", s), columns=["nflverse_game_id", "play_id", "defense_man_zone_type", "defense_coverage_type"]).with_columns(pl.col("play_id").cast(pl.Float64)) for s in seen])
    cov = called.join(cov.rename({"nflverse_game_id": "game_id"}), on=["game_id", "play_id"], how="inner")
    kind = pl.col("defense_man_zone_type")
    man = pl.when(kind.is_in(["MAN_COVERAGE", "ZONE_COVERAGE"])).then(kind == "MAN_COVERAGE")
    out["coverage"] = gather("coverage", [per_play(cov, "man", man), per_play(cov, "two_high", pl.col("defense_coverage_type").is_in(TWO_HIGH), pl.col("defense_coverage_type").is_not_null())]).filter(pl.col("season").is_in(seen))
    return out
