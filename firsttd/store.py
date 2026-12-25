"""The point-in-time tables this model reads. Same rules and same Store as the simulator.

    python -m firsttd.store [--seasons 2016-2026]

Every row has the UTC time it became public. Results, plays and everything counted from them become
public 12 hours after kickoff, snap counts after 36 hours, inactives 90 minutes before kickoff.
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl

from sim.ingest import build as sb
from sim.ingest import nflverse
from sim.ingest.ids import IdMap
from sim.ingest.store import AS_OF, Store
from sim.timeutil import UTC

from . import labels
from .seasons import default_seasons, download

ROOT = Path(__file__).resolve().parent / "cache" / "store"
MOVED = {"OAK": "LV", "SD": "LAC", "STL": "LA"}  # one code per club across seasons
AFTER = sb.LAG["plays"]
PLAYS = sorted({*labels.COLUMNS, "game_id", "play_id", "season", "week", "season_type", "home_team", "away_team", "posteam", "defteam", "qtr", "down", "ydstogo", "yardline_100", "play_type", "pass", "rush", "qb_kneel", "qb_spike", "qb_scramble",
                "epa", "success", "air_yards", "goal_to_go", "two_point_attempt", "rusher_player_id", "receiver_player_id", "passer_player_id", "half_seconds_remaining", "fixed_drive", "sack"})
# How a drive ends. GIVE is any other way the ball changes hands: interception, fumble, downs, missed field goal, safety.
ENDS = ["rush_td", "pass_td", "opp_td", "field_goal", "punt", "give", "end_of_half"]
RUSH_TD, PASS_TD, OPP_TD, FIELD_GOAL, PUNT, GIVE, END_OF_HALF = range(7)
RESULT = {"Field goal": FIELD_GOAL, "Punt": PUNT, "Turnover": GIVE, "Turnover on downs": GIVE, "Missed field goal": GIVE, "Safety": GIVE, "End of half": END_OF_HALF}
EARLY_PLAYS = 15


def moved(df, *cols):
    return df.with_columns(pl.col(c).replace(MOVED) for c in cols if c in df.columns)


def drives(plays):
    """One row per possession with at least one snap, and one row per kickoff."""
    p = plays.sort("game_id", *labels.ORDER)
    td = labels.touchdowns(p).select("game_id", "fixed_drive", "unit", "kind", "td_team").unique(["game_id", "fixed_drive"], keep="first", maintain_order=True)
    snap = p.filter(pl.col("down").is_not_null() & pl.col("posteam").is_not_null() & (pl.col("two_point_attempt").fill_null(0) == 0))
    d = snap.group_by("game_id", "fixed_drive", maintain_order=True).agg(
        pl.col("posteam").first().alias("team"), pl.col("defteam").first().alias("opp"), pl.col("home_team").first(), pl.col("season", "week").first(), pl.col("qtr").first(), pl.col("yardline_100").first().alias("start"),
        pl.col("game_seconds_remaining").first().alias("clock"), pl.col("half_seconds_remaining").first().alias("half_left"), pl.col("yardline_100").min().alias("closest"), pl.len().alias("plays"), pl.col("fixed_drive_result").first())
    d = d.join(td, on=["game_id", "fixed_drive"], how="left")
    code = (pl.when((pl.col("unit") == "offense") & (pl.col("kind") == "rush")).then(RUSH_TD).when((pl.col("unit") == "offense") & (pl.col("kind") == "pass")).then(PASS_TD)
            .when(pl.col("unit").is_not_null() & (pl.col("td_team") == pl.col("opp"))).then(OPP_TD).otherwise(pl.col("fixed_drive_result").replace_strict(RESULT, default=None, return_dtype=pl.Int32)))
    d = d.with_columns(code.cast(pl.Int32).alias("end"), (pl.col("qtr") >= 5).alias("overtime"), pl.when(pl.col("qtr") <= 2).then(1).when(pl.col("qtr") <= 4).then(2).otherwise(3).alias("half"))
    same = pl.col("half") == pl.col("half").shift(-1)
    over = lambda e: e.over("game_id")
    d = d.with_columns(over(pl.when(same).then(pl.col("clock").shift(-1))).alias("next_clock"), over(pl.when(same).then(pl.col("team").shift(-1))).alias("next_team"), over(pl.when(same).then(pl.col("start").shift(-1))).alias("next_start"),
                       over(pl.int_range(pl.len())).alias("n"), pl.int_range(pl.len()).over("game_id", "team").alias("own_n"))
    d = d.with_columns((pl.col("clock") - pl.coalesce("next_clock", pl.when(pl.col("half") == 1).then(1800).otherwise(0))).clip(0, 900).alias("seconds"))
    # Whether anyone had scored a touchdown before this drive began.
    scored = pl.col("end").is_in([RUSH_TD, PASS_TD, OPP_TD]).fill_null(True)
    d = d.with_columns(scored.cast(pl.Int32).cum_sum().over("game_id").alias("sum")).with_columns((pl.col("sum") - scored.cast(pl.Int32)).alias("tds_before")).drop("sum", "fixed_drive_result", "unit", "kind", "td_team")

    kicks = p.filter((pl.col("play_type") == "kickoff") & pl.col("posteam").is_not_null()).select("game_id", "season", "week", "play_id", "order_sequence", "fixed_drive", pl.col("posteam").alias("team"), "qtr", pl.col("game_seconds_remaining").alias("clock"), "touchdown", "td_team")
    kicks = kicks.with_columns(((pl.col("touchdown") == 1) & (pl.col("td_team") == pl.col("team"))).alias("returned"), pl.int_range(pl.len()).over("game_id").alias("n")).drop("touchdown", "td_team")
    kicks = kicks.join(d.select("game_id", "fixed_drive", "team", "start"), on=["game_id", "fixed_drive", "team"], how="left")
    return d, kicks


# -- How often a carry or a target from a given spot becomes a touchdown. Counted on 2016 to 2019 and then frozen, so
#    seasons used for testing never touch it. Written to params/spots.json by `python -m firsttd.store --fit-spots`.
SPOTS = Path(__file__).with_name("params") / "spots.json"
YARDS = [1, 2, 3, 4, 5, 6, 8, 10, 13, 16, 20, 30, 50, 100]      # upper edges, yards to the end zone


def zone(yl):
    return pl.Series(np.searchsorted(YARDS, yl.fill_null(100).to_numpy()))


def spot_codes(p):
    end_zone = (pl.col("air_yards") >= pl.col("yardline_100")).fill_null(False)
    return p.with_columns(zone(p["yardline_100"]).cast(pl.Int32).alias("zone"), end_zone.alias("end_zone"))


def carries(p):
    return p.filter((pl.col("play_type") == "run") & pl.col("rusher_player_id").is_not_null() & (pl.col("qb_kneel").fill_null(0) == 0) & (pl.col("two_point_attempt").fill_null(0) == 0) & pl.col("yardline_100").is_not_null())


def targets(p):
    return p.filter((pl.col("play_type") == "pass") & pl.col("receiver_player_id").is_not_null() & (pl.col("two_point_attempt").fill_null(0) == 0) & pl.col("yardline_100").is_not_null())


def fit_spots(plays):
    p = spot_codes(plays.filter(pl.col("season") <= 2019))
    rate = lambda df, col: [round(float((df.filter(pl.col("zone") == z)[col].fill_null(0).sum() + 0.5) / (df.filter(pl.col("zone") == z).height + 25)), 5) for z in range(len(YARDS))]
    t = targets(p)
    return {"rush": rate(carries(p), "rush_touchdown"), "target": rate(t.filter(~pl.col("end_zone")), "pass_touchdown"), "end_zone_target": rate(t.filter("end_zone"), "pass_touchdown")}


def opportunities(plays, spots):
    """Per player and game: carries and targets, where they came from, and the touchdowns an average player would get from them."""
    p = spot_codes(plays.sort("game_id", *labels.ORDER))
    scrimmage = pl.col("play_type").is_in(["pass", "run"]) & (pl.col("two_point_attempt").fill_null(0) == 0) & pl.col("down").is_not_null()
    p = p.with_columns(((scrimmage.cast(pl.Int32).cum_sum().over("game_id", "posteam")) <= EARLY_PLAYS).alias("early"))
    value = lambda name: pl.col("zone").replace_strict(dict(enumerate(spots[name])), return_dtype=pl.Float64)
    near = lambda n: pl.col("yardline_100") <= n
    c = carries(p).with_columns(value("rush").alias("x")).group_by("game_id", pl.col("posteam").alias("team"), pl.col("rusher_player_id").alias("gsis_id")).agg(
        pl.len().alias("carries"), pl.col("x").sum().alias("x_rush"), near(10).sum().alias("carries_10"), near(5).sum().alias("carries_5"), pl.col("goal_to_go").fill_null(0).sum().alias("carries_goal"),
        pl.col("early").sum().alias("carries_early"), pl.col("x").filter("early").sum().alias("x_rush_early"), (near(5) & (pl.col("qb_scramble").fill_null(0) == 0)).sum().alias("designed_5"), pl.col("rush_touchdown").fill_null(0).sum().alias("rush_tds"))
    t = targets(p).with_columns(pl.when("end_zone").then(value("end_zone_target")).otherwise(value("target")).alias("x")).group_by("game_id", pl.col("posteam").alias("team"), pl.col("receiver_player_id").alias("gsis_id")).agg(
        pl.len().alias("targets"), pl.col("x").sum().alias("x_rec"), near(20).sum().alias("targets_20"), near(10).sum().alias("targets_10"), pl.col("end_zone").sum().alias("targets_end_zone"), pl.col("goal_to_go").fill_null(0).sum().alias("targets_goal"),
        pl.col("early").sum().alias("targets_early"), pl.col("x").filter("early").sum().alias("x_rec_early"), pl.col("air_yards").fill_null(0).sum().alias("air_yards"), pl.col("pass_touchdown").fill_null(0).sum().alias("rec_tds"))
    out = c.join(t, on=["game_id", "team", "gsis_id"], how="full", coalesce=True)
    return out.with_columns(pl.col(x).fill_null(0).cast(pl.Float64) for x in out.columns if x not in ("game_id", "team", "gsis_id"))


def build(seasons, now):
    seasons = list(seasons)
    raw = moved(nflverse.read("games").filter(pl.col("season").is_in(seasons)), "home_team", "away_team")
    schedule, lines, results, gameday = sb.games_tables(raw, now)
    # The source names who coached the game, so a mid-season change must not show up before the week of the game.
    coaches = raw.select("game_id", "home_coach", "away_coach").join(schedule.select("game_id", "as_of", "kickoff"), on="game_id").with_columns(pl.max_horizontal("as_of", pl.col("kickoff") - pl.duration(days=5)).alias("as_of"))
    kicks, kick = sb.team_kickoffs(schedule), schedule.select("game_id", "kickoff")
    ids = IdMap(nflverse.read("players"))
    after = lambda df: sb.stamp(df.join(kick, on="game_id", how="inner"), pl.col("kickoff") + AFTER)
    plays = moved(pl.concat([nflverse.read("pbp", s).select(*PLAYS, "fixed_drive_result") for s in seasons], how="vertical_relaxed"), "home_team", "away_team", "posteam", "defteam", "td_team")
    parts = {k: [] for k in ("snaps", "injuries", "depth", "rosters")}
    for s in seasons:
        parts["snaps"].append(sb.snaps_table(moved(nflverse.read("snaps", s), "team", "opponent"), ids, kick))
        parts["injuries"].append(sb.injuries_table(moved(nflverse.read("injuries", s), "team"), kicks))
        parts["depth"].append(sb.depth_table(moved(nflverse.read("depth", s), "team", "club_code"), kicks))
        parts["rosters"].append(sb.roster_table(moved(nflverse.read("rosters", s), "team"), kicks))
    d, k = drives(plays)
    tds = labels.touchdowns(plays).select("game_id", "season", "week", "n", "qtr", pl.col("game_seconds_remaining").alias("clock"), "home_team", "away_team", pl.col("td_team").alias("team"), "unit", "kind", "direct", pl.col("td_player_id").alias("gsis_id"), "yardline_100")
    first = labels.first_touchdowns(plays).select("game_id", "unit", "kind", "direct", pl.col("td_team").alias("team"), pl.col("td_player_id").alias("gsis_id"), "qtr")
    tables = {"schedule": schedule, "lines": lines, "results": results, "gameday": gameday, "coaches": coaches.drop("kickoff"), "plays": after(plays), "drives": after(d), "kickoffs": after(k), "touchdowns": after(tds), "first": after(first),
              "opps": after(opportunities(plays, json.loads(SPOTS.read_text()))), **{n: pl.concat(v, how="vertical_relaxed") for n, v in parts.items()}}
    seen = sb.saved_injuries(kicks)
    if len(seen):  # practice reports the site saved itself, with the time it saw them
        inj = tables["injuries"]
        who = inj.select("game_id", "season", "week", "team", "gsis_id", "position", "full_name").unique(["game_id", "gsis_id"])
        tables["injuries"] = pl.concat([inj, seen.join(who, on=["season", "week", "gsis_id"], how="inner").with_columns(pl.lit(False).alias("as_of_estimated")).select(inj.columns)])
    tables["injuries"] = with_rest(tables["injuries"], seasons)
    held = labels.unsettled()
    tables.update({n: tables[n].filter(~pl.col("game_id").is_in(held)) for n in ("first", "touchdowns", "drives")})
    # A row we already hold cannot have become public later than now.
    return Store({n: t.with_columns(pl.min_horizontal("as_of", pl.lit(now).cast(AS_OF)).alias("as_of")) for n, t in tables.items()}, ROOT)


def with_rest(injuries, seasons):
    """Marks players whose only listed reason for missing practice is a day off. They nearly always play."""
    raw = pl.concat([moved(nflverse.read("injuries", s), "team").select(pl.col("season", "week").cast(pl.Int32), "team", "gsis_id", pl.col("practice_primary_injury").str.contains("(?i)resting").fill_null(False).alias("rest")) for s in seasons])
    raw = raw.unique(["season", "week", "team", "gsis_id"], keep="last", maintain_order=True)
    same = [pl.col("season").cast(pl.Int32), pl.col("week").cast(pl.Int32), "team", "gsis_id"]
    return injuries.join(raw, left_on=same, right_on=["season", "week", "team", "gsis_id"], how="left").with_columns(pl.col("rest").fill_null(False)).select(*injuries.columns, "rest")


def load():
    return Store(root=ROOT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default=default_seasons())
    ap.add_argument("--fit-spots", action="store_true")
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.seasons.split("-"))
    now = datetime.now(UTC).replace(microsecond=0)
    versions = download(lo, hi)
    if a.fit_spots:
        SPOTS.parent.mkdir(exist_ok=True)
        SPOTS.write_text(json.dumps(fit_spots(pl.concat([nflverse.read("pbp", s, [c for c in PLAYS]) for s in range(2016, 2020)], how="vertical_relaxed"))))
    s = build(range(lo, hi + 1), now)
    s.save()
    (ROOT / "meta.json").write_text(json.dumps({"built": now.isoformat(), "seasons": a.seasons, "sources": versions}, indent=1, sort_keys=True))
    for name, df in s.tables.items():
        print(f"{name:12} {len(df):>9,} rows  {df['as_of'].min()}  to  {df['as_of'].max()}")


if __name__ == "__main__":
    main()
