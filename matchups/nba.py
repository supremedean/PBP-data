"""NBA: what each defense gives up compared with what those players usually do, and where each player shoots from.

    python -m matchups.nba

A game is known 3.5 hours after its tip. Files come from `python -m nba.ingest`.
"""
import heapq
from datetime import datetime, timezone

import numpy as np
import polars as pl

from nba import ingest
from nba.features import OVER, group
from sim.ingest.store import AS_OF
from sim.timeutil import utc

from . import pull

STATS = ("pts", "rim_a", "rim_m", "t3a", "t3m", "fta", "orb", "drb", "ast", "tov", "blk")
SHOTS = ("rim_a", "rim_m", "mid_a", "three_a", "corner_a", "pull_a", "fast_a", "drive_a", "fga")
PLAYER = .5 ** (1 / 30)   # what a player usually does fades by half over 30 games
TEAM = .5 ** (1 / 25)     # what a defense gave up, over 25 games
POSITION = 100            # minutes of his position's average mixed into a player's own rate
PULL, SLOWER = 4, {"drb": 8, "t3a": 8, "tov": 8, "orb": 16, "t3m": 16}   # games of league average mixed into a defense
c = pl.col


def zones(pbp, season):
    """Shot counts per game and shooter."""
    f = pbp.filter(c("is_field_goal") & ~c("is_end_period_heave"))
    # points_attempted is missing in 2023 and 2024.
    far = c("text").str.to_lowercase().str.contains("three point|3-pt|three pointer") | (c("shot_distance") >= 24) | ((c("coordinate_y").abs() >= 22) & (c("shot_distance") >= 22))
    three = c("points_attempted") == 3 if season >= 2025 else far
    f = f.with_columns(three.fill_null(False).alias("th")).with_columns(
        pl.when("th").then(pl.lit("three")).when(c("shot_distance") <= 4).then(pl.lit("rim")).otherwise(pl.lit("mid")).alias("zone"),
        ((c("coordinate_y").abs() >= 21.5) & (c("coordinate_x").abs() >= 27)).alias("corner"))
    n = lambda e: e.sum().cast(pl.Int32)
    return f.group_by("game_id", c("shooter_player_id").alias("player")).agg(
        n(c("zone") == "rim").alias("rim_a"), n((c("zone") == "rim") & c("is_made_shot")).alias("rim_m"), n(c("zone") == "mid").alias("mid_a"), n(c("zone") == "three").alias("three_a"),
        n((c("zone") == "three") & c("corner")).alias("corner_a"), n(c("is_pullup")).alias("pull_a"), n(c("is_transition")).alias("fast_a"), n(c("is_driving")).alias("drive_a"), pl.len().cast(pl.Int32).alias("fga"))


def joined(games, box, pbp, season):
    """One row per player-game played: box score and shot counts. Shot counts are null for a game with no play-by-play."""
    b = box.filter(c("minutes") > 0).select(
        "game_id", "team_id", c("opponent_team_id").alias("opp"), c("athlete_id").alias("player"), c("athlete_display_name").alias("name"), c("athlete_position_abbreviation").alias("pos"), "minutes",
        c("points").alias("pts"), c("three_point_field_goals_attempted").alias("t3a"), c("three_point_field_goals_made").alias("t3m"), c("free_throws_attempted").alias("fta"),
        c("offensive_rebounds").alias("orb"), c("defensive_rebounds").alias("drb"), c("assists").alias("ast"), c("turnovers").alias("tov"), c("blocks").alias("blk"))
    b = b.join(games.select("game_id", "season", "tip", (c("tip") + OVER).cast(AS_OF).alias("as_of")), on="game_id")
    b = b.join(zones(pbp, season), on=["game_id", "player"], how="left")
    charted = c("game_id").is_in(pbp["game_id"].unique().implode())
    return b.with_columns(pl.when(charted).then(c(k).fill_null(0)).alias(k) for k in SHOTS).sort("tip", "game_id", "player")


def shots(seasons):
    """Per player-game counts for finished games of the seasons (named by the year they end in)."""
    return pl.concat([joined(ingest.games(s).filter("done"), pl.read_parquet(ingest.path("players", s)), pl.read_parquet(ingest.path("pbp", s)), s) for s in seasons], how="vertical_relaxed").sort("tip", "game_id", "player")


def season_of(at):
    return at.year + (at.month >= 8)


def recent(season):
    return [s for s in (season - 1, season) if ingest.path("pbp", s).exists()]


def usual(rows):
    """Adds e_<stat>: what the player usually does in the minutes he played, from games before this one only."""
    values = rows.select(c(k).cast(pl.Float64) for k in STATS).to_numpy()
    minutes = rows["minutes"].to_numpy()
    who, spot, tips, done = rows["player"].to_list(), [group(p) for p in rows["pos"]], rows["tip"].to_list(), rows["as_of"].to_list()
    zero = lambda: [np.zeros(len(STATS)), np.zeros(len(STATS))]  # totals, and the minutes behind each
    league, players, waiting = [zero() for _ in range(3)], {}, []
    out = np.full(values.shape, np.nan)
    for i in range(len(who)):
        while waiting and waiting[0][0] <= tips[i]:
            j = heapq.heappop(waiting)[1]
            seen = ~np.isnan(values[j])
            league[spot[j]][0] += np.where(seen, values[j], 0)
            league[spot[j]][1] += seen * minutes[j]
        total, mins = league[spot[i]]
        own = players.setdefault(who[i], zero())
        base = np.divide(total, mins, out=np.full(len(STATS), np.nan), where=mins > 0)
        out[i] = minutes[i] * (own[0] + POSITION * base) / (own[1] + POSITION)
        seen = ~np.isnan(values[i])
        own[0][:] = own[0] * PLAYER + np.where(seen, values[i], 0)
        own[1][:] = own[1] * PLAYER + seen * minutes[i]
        heapq.heappush(waiting, (done[i], i))
    return rows.with_columns(pl.Series(f"e_{k}", out[:, n], nan_to_null=True) for n, k in enumerate(STATS))


def opponents(at, season, data=None):
    """One row per team and stat: what opponents did against it this season over what they usually do, next to the average defense. 1 is average, place 1 is the highest.

    When scoring drops across the league, every defense holds players under their usual. That isn't the opponent's doing, so it is divided out."""
    data = shots(recent(season)) if data is None else data
    d = usual(data.filter(c("as_of") <= utc(at)).sort("tip", "game_id", "player")).filter(c("season") == season)
    long = pl.concat([d.select("game_id", "tip", c("opp").alias("team"), pl.lit(k).alias("stat"), c(k).cast(pl.Float64).alias("y"), c(f"e_{k}").alias("e")) for k in STATS]).drop_nulls(["y", "e"])
    g = long.group_by("stat", "team", "game_id", "tip").agg(c("y").sum(), c("e").sum())
    g = g.with_columns((pl.lit(TEAM) ** (pl.len() - c("tip").rank("ordinal")).over("stat", "team")).alias("w"), c("e").mean().over("stat").alias("typical"),
                       c("stat").replace_strict(SLOWER, default=PULL, return_dtype=pl.Float64).alias("k"))
    out = g.group_by("stat", "team").agg((c("w") * c("y")).sum().alias("y"), (c("w") * c("e")).sum().alias("e"), c("w").sum(), c("typical").first(), c("k").first(), pl.len().alias("games"))
    out = out.with_columns(((c("y") + c("k") * c("typical")) / (c("e") + c("k") * c("typical"))).fill_nan(1.0).alias("ratio")).with_columns(c("ratio") / c("ratio").mean().over("stat"), pull.reliability(c("w"), c("k")).alias("reliability"))
    return out.with_columns(c("ratio").rank("min", descending=True).over("stat").alias("place")).select("team", "stat", "ratio", "place", "games", "reliability").sort("stat", "place", "team")


def diets(at, data=None):
    """Per player: where his shots come from, with recent games counting more (half over 30 of his games)."""
    at = utc(at)
    data = shots(recent(season_of(at))) if data is None else data
    d = data.filter((c("as_of") <= at) & c("fga").is_not_null()).sort("tip", "game_id")
    d = d.with_columns((pl.lit(PLAYER) ** (pl.len() - 1 - pl.int_range(pl.len())).over("player")).alias("w"))
    share = lambda k, name: ((c("w") * c(k)).sum() / (c("w") * c("fga")).sum()).alias(name)
    out = d.group_by("player").agg(c("name").last(), share("rim_a", "rim"), share("mid_a", "mid"), share("three_a", "three"), share("pull_a", "pull_up"), share("fast_a", "fast_break"),
                                   c("fga").sum().alias("attempts"), c("w"), c("fga"))
    # Every attempt carries its game's weight.
    worth = pl.Series("effective", [pull.effective(np.repeat(w, n)) for w, n in zip(out["w"], out["fga"])], dtype=pl.Float64)
    return out.with_columns(worth).drop("w", "fga").filter(c("attempts") > 0).sort("player")


def main():
    now = datetime.now(timezone.utc)
    season = season_of(now)
    data = shots(recent(season))
    names = dict(pl.read_parquet(ingest.path("schedule", season)).select(c("home_id").cast(pl.Int32), "home_abbreviation").unique().iter_rows())
    o = opponents(now, season, data).with_columns(c("team").replace_strict(names, default=None, return_dtype=pl.String).alias("abbr"))
    with pl.Config(tbl_rows=40, tbl_cols=20, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True, tbl_width_chars=200):
        print(f"Defenses, {season}: opponents against their usual, first 10 teams (games {o['games'].min()} to {o['games'].max()})")
        print(o.with_columns(c("ratio").round(3)).pivot(on="stat", index="abbr", values="ratio").sort("abbr").head(10))
        print("\nShot diets, most attempts")
        print(diets(now, data).sort("attempts", descending=True).head(10).drop("player").with_columns(pl.selectors.float().round(2)))


if __name__ == "__main__":
    main()
