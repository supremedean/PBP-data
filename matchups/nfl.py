"""NFL: what each defense likes to do, and whether a receiver is looked for more or less when it does.

    python -m matchups.nfl

Participation (who was on the field, coverage) is published once a season, so it counts from March 1 after the season, and
there is none for the season being played. Blitz and box come from FTN charting (2022 on), 72 hours after kickoff. Pressure
comes from PFR, 36 hours after. A number that cannot be had is left out, never guessed.

Sacks and scrambles have no coverage label before 2023: man and two-high shares before then are of throws only, and QB
scramble splits from before 2023 must never be reported.
"""
import time
from datetime import datetime, timedelta, timezone

import polars as pl

from sim.features import scheme
from sim.ingest import nflverse
from sim.ingest.store import AS_OF
from sim.timeutil import eastern_kickoff, utc

from . import pull

SEASONS = range(2018, 2027)
LAST_COVERAGE = 2025
CHARTED, PRESSED = timedelta(hours=72), timedelta(hours=36)
ONE_HIGH = ["COVER_0", "COVER_1", "COVER_3"]
TWO_HIGH = ["COVER_2", "COVER_4", "COVER_6", "2_MAN", "COVER_9"]
HALF_LIFE = 27      # weeks
REGULAR = 200       # labelled dropbacks on the field in a season to count as a regular when setting the pull
SIDES = {"man": ("man", "zone"), "two_high": ("two_high", "one_high"), "blitz": ("blitz", "no_blitz")}
SOURCE = {"man": "participation", "two_high": "participation", "blitz": "FTN charting", "pressure": "PFR", "light_box": "FTN charting", "heavy_box": "FTN charting"}
PBP = ["game_id", "play_id", "season_type", "posteam", "defteam", "sack", "qb_scramble", "qb_spike", "two_point_attempt", "receiver_player_id", "rusher_player_id", "down", "play_type", "qb_dropback", "yardline_100"]
PART = ["nflverse_game_id", "play_id", "offense_players", "defense_man_zone_type", "defense_coverage_type"]
c = pl.col


def fetch(seasons=SEASONS):
    """Downloads what is missing from sim/cache/raw. The season being played is not refreshed here (nflverse.download does that), except PFR."""
    seasons = list(seasons)
    nflverse.RAW.mkdir(parents=True, exist_ok=True)

    def grab(file, url):
        body, _ = nflverse.get(nflverse.BASE + url)
        tmp = file.with_suffix(".tmp")
        tmp.write_bytes(body)
        pl.read_parquet_schema(tmp)  # refuse a broken download
        tmp.replace(file)

    for name, url in nflverse.SINGLE.items():
        if not nflverse.path(name).exists():
            grab(nflverse.path(name), url)
    for name in ("pbp", "ftn"):
        url, first = nflverse.SEASONAL[name]
        for s in seasons:
            if s >= first and not nflverse.path(name, s).exists():
                grab(nflverse.path(name, s), url.format(s))
    newest = nflverse.path("pfr", max(seasons))
    stale = newest.exists() and time.time() - newest.stat().st_mtime > 12 * 3600
    scheme.fetch(seasons, LAST_COVERAGE)
    if stale:
        grab(newest, scheme.EXTRA["pfr"].format(max(seasons)))


def tables(pbp, games, part, ftn):
    """The dropback table and the running back run table from one season's raw files. `part` may be None.

    `games` has game_id, kickoff. Every play has `as_of` (charting public) and `part_as_of` (participation public).
    `pbp` needs a `rb` column: whether the rusher is a running back.
    """
    d = pbp.with_columns(c("play_id").cast(pl.Float64)).filter((c("two_point_attempt").fill_null(0) == 0) & c("down").is_not_null() & (c("season_type") == "REG"))
    d = d.join(games.select("game_id", "season", "kickoff"), on="game_id")
    part = pl.DataFrame(schema={"nflverse_game_id": pl.String, "play_id": pl.Float64, "offense_players": pl.String, "defense_man_zone_type": pl.String, "defense_coverage_type": pl.String}) if part is None else part
    d = d.join(part.rename({"nflverse_game_id": "game_id"}).with_columns(c("play_id").cast(pl.Float64)), on=["game_id", "play_id"], how="left")
    ftn = pl.DataFrame(schema={"nflverse_game_id": pl.String, "nflverse_play_id": pl.Float64, "n_blitzers": pl.Int32, "n_defense_box": pl.Int32}) if ftn is None else ftn
    ftn = ftn.select(c("nflverse_game_id").alias("game_id"), c("nflverse_play_id").cast(pl.Float64).alias("play_id"), "n_blitzers", "n_defense_box").unique(["game_id", "play_id"])
    d = d.join(ftn, on=["game_id", "play_id"], how="left")
    kind, shell = c("defense_man_zone_type"), c("defense_coverage_type")
    d = d.with_columns((c("kickoff") + CHARTED).cast(AS_OF).alias("as_of"), pl.datetime(c("season") + 1, 3, 1, time_zone="UTC").cast(AS_OF).alias("part_as_of"))
    drops = d.filter((c("qb_dropback") == 1) & (c("qb_spike").fill_null(0) == 0)).select(
        "season", "game_id", "posteam", "defteam", "kickoff", "as_of", "part_as_of",
        c("offense_players").str.split(";").alias("on"), c("receiver_player_id").alias("receiver"), (c("qb_scramble").fill_null(0) == 1).alias("scramble"),
        pl.when(kind == "MAN_COVERAGE").then(True).when(kind == "ZONE_COVERAGE").then(False).alias("man"),
        pl.when(shell.is_in(TWO_HIGH)).then(True).when(shell.is_in(ONE_HIGH)).then(False).alias("two_high"),
        (c("n_blitzers") > 0).alias("blitz"))
    runs = d.filter((c("play_type") == "run") & (c("qb_scramble").fill_null(0) == 0) & (c("yardline_100") > 10) & c("rb")).select(
        "season", "game_id", "defteam", "as_of", pl.when(c("n_defense_box") > 0).then(c("n_defense_box")).cast(pl.Int32).alias("box"))
    return drops, runs


def positions():
    p = nflverse.read("players", columns=["gsis_id", "position"]).drop_nulls("gsis_id")
    return p.select(c("gsis_id").alias("player"), c("position").replace({"FB": "RB", "HB": "RB"}))


def plays(seasons=SEASONS):
    """(dropbacks, running back runs outside the 10) for the regular seasons asked for, from the cached files."""
    backs = positions().filter(c("position") == "RB")["player"].implode()
    g = nflverse.read("games", columns=["game_id", "season", "gameday", "gametime"]).filter(c("season").is_in(list(seasons))).drop_nulls(["gameday", "gametime"])
    g = g.with_columns(pl.Series("kickoff", [eastern_kickoff(a, b) for a, b in g.select("gameday", "gametime").iter_rows()], dtype=AS_OF))
    out = []
    for s in seasons:
        pbp = nflverse.read("pbp", s, PBP).drop("season", strict=False).with_columns(c("rusher_player_id").is_in(backs).fill_null(False).alias("rb"))
        part = pl.read_parquet(nflverse.path("coverage", s), columns=PART) if nflverse.path("coverage", s).exists() else None
        ftn = nflverse.read("ftn", s) if nflverse.path("ftn", s).exists() else None
        out.append(tables(pbp, g, part, ftn))
    return tuple(pl.concat(t, how="vertical_relaxed") for t in zip(*out))


def pressures(drops, pfr):
    """One row per game and defense: pressures (PFR) out of dropbacks."""
    n = drops.group_by("season", "game_id", "posteam", "defteam", "kickoff").agg(pl.len().alias("n"))
    hit = pfr.group_by("game_id", c("team").alias("posteam")).agg(c("times_pressured").sum().alias("hit"))
    return n.join(hit, on=["game_id", "posteam"]).select("season", "game_id", c("defteam").alias("team"), "hit", "n", (c("kickoff") + PRESSED).cast(AS_OF).alias("as_of"))


def load(seasons=SEASONS):
    drops, runs = plays(seasons)
    pfr = pl.concat([nflverse.read("pfr", s, ["game_id", "team", "times_pressured"]) for s in seasons if nflverse.path("pfr", s).exists()], how="vertical_relaxed")
    return {"drops": drops, "runs": runs, "pfr": pressures(drops, pfr), "positions": positions()}


def traits(data):
    """One row per trait, game and defense: `hit` of `n` plays, and when that was public."""
    def per_game(d, name, value, as_of="as_of"):
        d = d.filter(value.is_not_null()).group_by("season", "game_id", c("defteam").alias("team"), c(as_of).alias("as_of")).agg(value.sum().cast(pl.Float64).alias("hit"), pl.len().cast(pl.Float64).alias("n"))
        return d.select(pl.lit(name).alias("trait"), "season", "game_id", "team", "hit", "n", "as_of")

    drops, runs = data["drops"], data["runs"]
    pressed = data["pfr"].select(pl.lit("pressure").alias("trait"), "season", "game_id", "team", c("hit").cast(pl.Float64), c("n").cast(pl.Float64), "as_of")
    return pl.concat([per_game(drops, "man", c("man"), "part_as_of"), per_game(drops, "two_high", c("two_high"), "part_as_of"), per_game(drops, "blitz", c("blitz")),
                      pressed, per_game(runs, "light_box", c("box") <= 6), per_game(runs, "heavy_box", c("box") >= 8)], how="vertical_relaxed")


def defenses(at, season, data=None):
    """One row per team and trait, as known at `at` while `season` is played: this season's number, else last season's, else no row."""
    data = data or load(range(season - 1, season + 1))
    known = traits(data).filter((c("as_of") <= utc(at)) & c("season").is_in([season - 1, season]))
    known = known.filter(c("season") == c("season").max().over("trait"))
    out = known.group_by("trait", "season", "team").agg(c("hit").sum(), c("n").sum().cast(pl.Int64).alias("plays"), c("game_id").n_unique().alias("games"))
    return out.with_columns(
        (c("hit") / c("plays")).alias("value"), (c("hit").sum() / c("plays").sum()).over("trait").alias("league")
    ).with_columns(
        c("value").rank("min", descending=True).over("trait").alias("place"), c("trait").replace_strict(SOURCE).alias("source"),
        pl.when(c("season") == season).then(pl.lit("observed this season")).otherwise(pl.lit("observed last season only")).alias("status")
    ).select("team", "trait", "value", "league", "place", "plays", "games", "season", "source", "status").sort("trait", "place", "team")


def players(at, groups=("WR", "TE", "RB"), data=None):
    """One row per player, trait and situation: how often he is thrown to there, and that against what his overall rate says (`split`)."""
    at = utc(at)
    data = data or load()
    d = data["drops"].filter((c("as_of") <= at) & (c("part_as_of") <= at) & ~c("scramble") & c("on").is_not_null())
    d = d.with_row_index("play").explode("on").rename({"on": "player"}).join(data["positions"].filter(c("position").is_in(list(groups))), on="player")
    d = d.with_columns((c("receiver") == c("player")).fill_null(False).cast(pl.Float64).alias("t"),
                       (.5 ** ((pl.lit(at) - c("kickoff")).dt.total_seconds() / (7 * 86400 * HALF_LIFE))).alias("w"))
    long = pl.concat([d.filter(c(k).is_not_null()).select("season", "position", "player", "t", "w", pl.lit(k).alias("trait"), pl.when(c(k)).then(pl.lit(a)).otherwise(pl.lit(b)).alias("situation"))
                      for k, (a, b) in SIDES.items()])
    long = long.with_columns(c("t").mean().over("season", "position", "trait", "situation").alias("league"))

    # The pull: twice what a busy regular is expected to see in this situation in one season.
    year = long.group_by("season", "position", "player", "trait", "situation").agg(c("league").sum().alias("e"), pl.len().alias("snaps"))
    year = year.with_columns(c("snaps").sum().over("season", "player", "trait").alias("total"))
    # With nobody that busy yet, the busiest stand in.
    year = year.filter(c("total") >= pl.min_horizontal(pl.lit(REGULAR), c("total").max().over("position", "trait")))
    k = year.group_by("position", "trait", "situation").agg((2 * c("e").quantile(.8, "linear")).alias("k"))

    out = long.group_by("player", "position", "trait", "situation").agg(
        pl.len().alias("snaps"), c("t").sum().cast(pl.Int64).alias("targets"), c("t").mean().alias("rate"), (c("w") * c("t")).sum().alias("y"),
        (c("w") * c("league")).sum().alias("e"), c("w").sum().alias("sw"), (c("w") ** 2).sum().alias("sw2")).join(k, on=["position", "trait", "situation"])
    out = out.with_columns((c("y").sum() / c("e").sum()).over("player", "trait").fill_nan(1.0).alias("own"))
    out = out.with_columns(pull.split(c("y"), c("e"), c("own"), c("k")).fill_nan(1.0).alias("split"), (c("sw") ** 2 / c("sw2")).alias("effective"), pull.reliability(c("e"), c("k")).alias("reliability"))
    out = out.with_columns(c("reliability").map_elements(pull.confidence, return_dtype=pl.String).alias("confidence"))
    return out.select("player", "position", "trait", "situation", "snaps", "targets", "rate", "split", "effective", "reliability", "confidence").sort("player", "trait", "situation")


def main():
    fetch()
    data, now = load(), datetime.now(timezone.utc)
    season = now.year - (now.month < 8)
    d = defenses(now, season, data)
    pct = lambda x: f"{x:.0%}"
    with pl.Config(tbl_rows=40, tbl_cols=20, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True, tbl_width_chars=200):
        print(f"Defenses, {season}: league rates")
        print(d.group_by("trait").agg(c("season", "status", "source").first(), c("league").first().round(3), pl.len().alias("teams"), c("games").max(), c("plays").sum()).sort("trait"))
        wide = d.with_columns(pl.format("{}% ({})", (c("value") * 100).round(0).cast(pl.Int32), "place").alias("v")).pivot(on="trait", index="team", values="v").sort("team")
        print("\nShare (place, 1 = highest), first 10 teams")
        print(wide.head(10))
        p = players(now, data=data).join(nflverse.read("players", columns=["gsis_id", "display_name"]).rename({"gsis_id": "player"}), on="player", how="left")
        top = p.filter((c("trait") == "man") & (c("situation") == "man") & (c("position") == "WR") & (c("snaps") >= 150))
        print("\nWide receivers against man: most and least looked for, against their own overall rate")
        show = top.sort("split", descending=True).select("display_name", "snaps", "targets", c("rate").map_elements(pct, pl.String), c("split").round(3), c("effective").round(0), c("reliability").round(2), "confidence")
        print(pl.concat([show.head(6), show.tail(4)]))


if __name__ == "__main__":
    main()
