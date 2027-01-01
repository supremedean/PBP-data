"""Builds the point-in-time store from downloaded files.

    python -m sim.ingest.build --seasons 2020-2026 [--no-weather]

How each source gets its as_of when it does not publish one:
    results and play-by-play   the day after the game (12 hours after kickoff)
    snap counts                36 hours after kickoff
    FTN charting               72 hours after kickoff (FTN says within 48 hours of the game)
    closing lines              one second before kickoff, never earlier
    inactives, starting QBs    90 minutes before kickoff (the starter is read from the game's first pass play, see real_starters)
    weekly roster status       24 hours before kickoff, with game-day inactives shown as active
    injuries to 2024           the file's own time; from 2025, timeutil.final_injury_report()
    depth charts to 2024       24 hours before kickoff; from 2025, the snapshot's own time
"""
import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl

from ..snapshot import season_of
from ..timeutil import EASTERN, UTC, eastern_kickoff, final_injury_report, pregame, utc
from . import nflverse, weather
from .ids import IdMap, team
from .store import AS_OF, Store

HOUR = timedelta(hours=1)
ROUND_OVER = 4 * HOUR   # after its last kickoff, a week's games are over and the next playoff round's games are named
SITE = Path(__file__).resolve().parents[2] / "data" / "schedule.js"
ROUNDS = {19: "WC", 20: "DIV", 21: "CON"}   # the Super Bowl is on neutral ground and named two weeks ahead, so nflverse has it in time
LAG = {"plays": 12 * HOUR, "player_week": 12 * HOUR, "results": 12 * HOUR, "snaps": 36 * HOUR, "ftn": 72 * HOUR}
PLAYS = ["game_id", "play_id", "season", "week", "season_type", "home_team", "away_team", "posteam", "defteam", "qtr", "down", "ydstogo", "yardline_100",
         "game_seconds_remaining", "half_seconds_remaining", "score_differential", "play_type", "pass", "rush", "sack", "qb_scramble", "qb_kneel", "qb_spike",
         "shotgun", "no_huddle", "complete_pass", "interception", "fumble_lost", "touchdown", "yards_gained", "air_yards", "yards_after_catch", "epa", "success",
         "wp", "xpass", "pass_oe", "cpoe", "two_point_attempt", "penalty", "passer_player_id", "rusher_player_id", "receiver_player_id", "drive", "time_of_day",
         "out_of_bounds", "penalty_team", "penalty_yards", "first_down_penalty", "home_timeouts_remaining", "away_timeouts_remaining", "td_team", "return_touchdown", "safety",
         "field_goal_result", "extra_point_result", "two_point_conv_result", "kick_distance", "punt_blocked", "own_kickoff_recovery", "order_sequence", "home_score", "away_score"]
FTN = ["is_motion", "is_play_action", "is_screen_pass", "is_no_huddle", "is_rpo", "is_qb_out_of_pocket", "n_defense_box", "n_blitzers", "n_pass_rushers"]


def site_games(path=SITE):
    """{week: games} of the NFL from the site's own schedule, which the site's update job reads from ESPN."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
        return {int(w): games for w, games in json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"].items()}
    except (OSError, ValueError, KeyError):
        return {}


def with_site_playoffs(raw, now, weeks):
    """The games file with the coming playoff games ESPN already names and nflverse doesn't yet, and ESPN's id where nflverse left it out.

    nflverse adds a round by hand some time after it is set, and nothing can be simulated before a game is in this file. A game
    made here has the id nflverse will give it, so it stays the same game when nflverse has it. The home team plays where it
    last played at home.
    """
    season, rows = season_of(now), []
    have = {(r["season"], r["week"], r["home_team"], r["away_team"]): r for r in raw.filter(pl.col("season") == season).iter_rows(named=True)}
    if not have:
        return raw
    this = raw.filter(pl.col("season") == season).sort("gameday", "gametime")
    espn = {}
    for week, kind in ROUNDS.items():
        for g in weeks.get(week, []):
            home, away = team(g["home"]["abbr"]), team(g["away"]["abbr"])
            if (season, week, home, away) in have:
                if not have[season, week, home, away]["espn"]:
                    espn[have[season, week, home, away]["game_id"]] = str(g["id"])
                continue
            kickoff = utc(g["startUtc"])
            if g.get("statusName") != "STATUS_SCHEDULED" or g.get("timeTbd") or g.get("statusText") == "TBD" or kickoff <= now or season_of(kickoff) != season:
                continue
            local = kickoff.astimezone(EASTERN)
            last = {t: this.filter(((pl.col("home_team") == t) | (pl.col("away_team") == t)) & (pl.col("gameday") < f"{local:%Y-%m-%d}")) for t in (home, away)}
            place = last[home].filter((pl.col("home_team") == home) & (pl.col("location") == "Home"))
            if not len(place) or not len(last[away]):
                continue
            rest = {t: (local.date() - datetime.fromisoformat(d["gameday"][-1]).date()).days for t, d in last.items()}
            met = this.filter((pl.col("home_team") == home) & (pl.col("away_team") == away) | (pl.col("home_team") == away) & (pl.col("away_team") == home))
            rows.append({"game_id": f"{season}_{week}_{away}_{home}", "season": season, "game_type": kind, "week": week, "gameday": f"{local:%Y-%m-%d}", "weekday": f"{local:%A}", "gametime": f"{local:%H:%M}",
                         "away_team": away, "home_team": home, "location": "Home", "espn": str(g["id"]), "away_rest": rest[away], "home_rest": rest[home], "div_game": int(bool(len(met)) and bool(met["div_game"].max())),
                         **{k: place[k][-1] for k in ("roof", "surface", "stadium_id", "stadium")}})
    if espn:
        raw = raw.with_columns(pl.col("game_id").replace_strict(espn, default=pl.col("espn"), return_dtype=pl.String).alias("espn"))
    if rows:
        print(f"not at nflverse yet, taken from the site's schedule: {', '.join(r['game_id'] for r in rows)}", flush=True)
        raw = pl.concat([raw, pl.DataFrame(rows, schema={k: raw.schema[k] for k in rows[0]})], how="diagonal")
    return raw


def stamp(df, expr):
    return df.with_columns(expr.cast(AS_OF).alias("as_of"))


def games_tables(raw, now):
    kick = [eastern_kickoff(a, b) for a, b in raw.select("gameday", "gametime").iter_rows()]
    g = raw.with_columns(pl.Series("kickoff", kick, dtype=AS_OF)).drop_nulls("kickoff")
    base = ["game_id", "season", "week", "game_type", "kickoff", "home_team", "away_team"]
    # The regular season is announced in May. A playoff round's games are known once the round before is over. Five days before
    # kickoff, as this once said, is later than that: a Monday night wild card game could not be simulated until Wednesday evening.
    over = g.group_by("season", "week").agg((pl.col("kickoff").max() + ROUND_OVER).alias("known")).with_columns(pl.col("week") + 1)
    g = g.join(over, on=["season", "week"], how="left", maintain_order="left")
    may = pl.when(pl.col("game_type") == "REG").then(pl.datetime(pl.col("season"), 5, 15, time_zone="UTC")).otherwise(pl.min_horizontal(pl.col("known").fill_null(pl.col("kickoff") - pl.duration(days=5)), pl.col("kickoff") - HOUR))
    schedule = stamp(g.select(*base, "location", "home_rest", "away_rest", "div_game", "stadium_id", "surface", "espn", pl.col("roof").alias("roof_listed"), "known"), may).drop("known")
    # Whether a retractable roof was open is only known on the day, so it does not belong in the schedule.
    schedule = schedule.with_columns(pl.when(pl.col("roof_listed").is_in(["open", "closed"])).then(None).otherwise(pl.col("roof_listed")).alias("roof_listed"))
    played = pl.col("home_score").is_not_null()
    before = pl.Series("before", [pregame(k) for k in g["kickoff"]], dtype=AS_OF)
    known_line = pl.when(played | (pl.col("kickoff") <= now)).then(pl.col("before")).otherwise(pl.lit(now).cast(AS_OF))
    lines = stamp(g.with_columns(before).filter(pl.col("spread_line").is_not_null() & pl.col("total_line").is_not_null())
                  .select("game_id", "before", "kickoff", "home_score", "spread_line", "total_line", "home_moneyline", "away_moneyline"), known_line).drop("before", "kickoff", "home_score")
    results = stamp(g.filter(played).select("game_id", "season", "week", "kickoff", "home_team", "away_team", "home_score", "away_score", "overtime", "roof", "temp", "wind", "referee"), pl.col("kickoff") + LAG["results"])
    gameday = stamp(g.filter(played).select("game_id", "home_qb_id", "away_qb_id", "roof", "kickoff"), pl.col("kickoff") - pl.duration(minutes=90)).drop("kickoff")
    return schedule, lines, results, gameday


def real_starters(gameday, plays, rosters):
    """The games file names the wrong starting quarterback in some weeks of recent seasons (it keeps last week's man: 37 team games in 2024,
    17 in 2026, none in 2023). For a game with play-by-play, the starter is the quarterback of the team's first pass play or sack."""
    qbs = rosters.filter(pl.col("position") == "QB").select("game_id", pl.col("gsis_id").alias("passer_player_id")).unique()
    first = plays.filter(pl.col("passer_player_id").is_not_null() & ((pl.col("pass") == 1) | (pl.col("sack") == 1))).join(qbs, on=["game_id", "passer_player_id"], how="semi")
    first = first.sort("game_id", "play_id").group_by("game_id", "posteam", maintain_order=True).agg(pl.col("passer_player_id").first().alias("qb"))
    for side in ("home", "away"):
        seen = first.join(plays.select("game_id", pl.col(f"{side}_team").alias("posteam")).unique(), on=["game_id", "posteam"], how="semi").select("game_id", pl.col("qb").alias(f"{side}_seen"))
        gameday = gameday.join(seen, on="game_id", how="left").with_columns(pl.coalesce(f"{side}_seen", f"{side}_qb_id").alias(f"{side}_qb_id")).drop(f"{side}_seen")
    return gameday


def team_kickoffs(schedule):
    cols = ["game_id", "season", "week", "kickoff"]
    return pl.concat([schedule.select(*cols, pl.col(s).alias("team")) for s in ("home_team", "away_team")])


def injuries_table(raw, kicks):
    """Rows are the final report for the week. From 2025 the source has no filing time."""
    if "date_modified" not in raw.columns:
        raw = raw.with_columns(pl.lit(None, dtype=AS_OF).alias("date_modified"))
    df = raw.join(kicks, on=["season", "week", "team"], how="inner")
    rule = pl.Series("rule", [final_injury_report(k) for k in df["kickoff"]], dtype=AS_OF)
    df = df.with_columns(rule, pl.col("date_modified").cast(AS_OF))
    df = df.select("season", "week", "game_id", "team", "gsis_id", "position", "full_name", "report_status", "report_primary_injury", "practice_status",
                   pl.col("date_modified").is_null().alias("as_of_estimated"), pl.coalesce("date_modified", "rule").alias("as_of"))
    return df.sort("as_of").unique(["game_id", "team", "gsis_id"], keep="last", maintain_order=True)


SAVED = Path(__file__).resolve().parents[2] / "data" / "sim"


def saved_injuries(kicks, folder=SAVED / "injuries"):
    """Reports we saw ourselves, with the time we saw them. These beat any estimated time."""
    rows = [json.loads(x) for f in sorted(folder.glob("*.jsonl")) for x in f.read_text(encoding="utf-8").splitlines()]
    rows = [{"season": season_of(utc(t)), "week": w, "gsis_id": p, "report_status": s, "practice_status": pr, "report_primary_injury": i, "as_of": utc(t)}
            for t, source, p, w, s, pr, i, *_ in rows if source == "nflverse"]
    schema = {"season": pl.Int32, "week": pl.Int32, "gsis_id": pl.String, "report_status": pl.String, "practice_status": pl.String, "report_primary_injury": pl.String, "as_of": AS_OF}
    return pl.DataFrame(rows, schema=schema)


def club_reports(kicks, ids, path=SAVED.parent / "news" / "nfl-report.json"):
    """The clubs' reports of this week from NFL.com, saved by the news job (news/CONTRACT.md) the evening they come out. nflverse's file
    has them the next morning, with the injury, which this page often leaves empty at first. A version that only fills in injuries is not
    a new day's practice, so its time counts as estimated."""
    page = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if page.get("schema") != 1:
        return None
    said = lambda v: v and sorted((r["name"], r["practice"] or "", r["status"] or "") for r in v["rows"])
    rows = [{"season": page["season"], "week": page["week"], "team": team(club), "gsis_id": ids.by_name(r["name"], club), "position": r["pos"], "full_name": r["name"], "report_status": r["status"],
             "report_primary_injury": r["injury"] or None, "practice_status": r["practice"], "as_of_estimated": said(v) == said(before), "as_of": utc(v["at"])}
            for club, versions in page["teams"].items() for before, v in zip([None, *versions], versions) for r in v["rows"]]
    texts = ("team", "gsis_id", "position", "full_name", "report_status", "report_primary_injury", "practice_status")
    d = pl.DataFrame(rows, schema={"season": pl.Int32, "week": pl.Int32, **{k: pl.String for k in texts}, "as_of_estimated": pl.Boolean, "as_of": AS_OF})
    return d.drop_nulls("gsis_id").join(kicks.select("season", "week", "team", "game_id"), on=["season", "week", "team"], how="inner")


def without_repeats(injuries, seen):
    """nflverse's file has no times, so each row counts as new now. One that we saved before with the same words is as old as that copy, and a
    newer report from elsewhere must win over it. A copy first saved after the final report was due, or after kickoff, says nothing about that."""
    words = ["game_id", "gsis_id", "report_status", "practice_status"]
    newest = seen.sort("as_of", maintain_order=True).unique(["game_id", "gsis_id"], keep="last").select(*words, pl.col("as_of").alias("saved"))
    known = injuries.with_row_index("row").filter("as_of_estimated").join(newest, on=words, nulls_equal=True).filter(pl.col("saved") <= pl.col("as_of"))["row"]
    return injuries.with_row_index("row").filter(~pl.col("row").is_in(known.implode())).drop("row")


def prop_lines_table(ids, folder=SAVED / "lines"):
    """ESPN's DraftKings lines. Only lines we saw before kickoff can be used as inputs; opening and
    last lines have no reliable time, so they become visible at kickoff and serve for grading."""
    rows = []
    for f in sorted(folder.glob("*.json")):
        for gid, g in json.loads(f.read_text(encoding="utf-8")).items():
            ko = utc(g["ko"])
            for key, p in g["props"].items():
                espn, stat = key.split("|")
                kinds = [("seen", x, datetime.fromtimestamp(m * 60, UTC)) for m, x in p.get("m", [])] + [(k, p[c], ko) for k, c in (("open", "o"), ("last", "l")) if p.get(c) is not None]
                rows += [{"espn": gid, "gsis_id": ids.espn.get(espn), "stat": stat, "kind": k, "line": float(x), "as_of": t} for k, x, t in kinds]
    return pl.DataFrame(rows, schema={"espn": pl.String, "gsis_id": pl.String, "stat": pl.String, "kind": pl.String, "line": pl.Float64, "as_of": AS_OF})


def depth_table(raw, kicks):
    if "dt" in raw.columns:
        return raw.filter(pl.col("gsis_id").is_not_null()).select(
            pl.col("team"), "gsis_id", pl.col("pos_abb").alias("slot"), pl.col("pos_rank").cast(pl.Int32).alias("rank"),
            pl.col("dt").str.to_datetime("%Y-%m-%dT%H:%M:%SZ", time_zone="UTC").cast(AS_OF).alias("as_of")).unique(["team", "gsis_id", "slot", "as_of"], maintain_order=True)
    df = raw.rename({"club_code": "team"}).join(kicks, on=["season", "week", "team"], how="inner")
    return stamp(df.select("team", "gsis_id", pl.col("depth_position").alias("slot"), pl.col("depth_team").cast(pl.Int32, strict=False).alias("rank"), "kickoff"),
                 pl.col("kickoff") - 24 * HOUR).drop("kickoff").unique(["team", "gsis_id", "slot", "as_of"], maintain_order=True)


def roster_table(raw, kicks):
    df = raw.filter(pl.col("gsis_id").is_not_null()).join(kicks, on=["season", "week", "team"], how="inner").select("game_id", "season", "week", "team", "gsis_id", "position", "full_name", "status", "kickoff")
    early = stamp(df.with_columns(pl.col("status").replace("INA", "ACT")), pl.col("kickoff") - 24 * HOUR)
    final = stamp(df.filter(pl.col("status").is_in(["ACT", "INA"])), pl.col("kickoff") - pl.duration(minutes=90))
    return pl.concat([early, final]).drop("kickoff").unique(["game_id", "gsis_id", "as_of"], keep="last", maintain_order=True)


def snaps_table(raw, ids, kick):
    df = raw.with_columns(pl.col("pfr_player_id").replace_strict(ids.pfr, default=None, return_dtype=pl.String).alias("gsis_id")).drop_nulls("gsis_id")
    df = df.join(kick, on="game_id", how="inner").select("game_id", "season", "week", "kickoff", "team", pl.col("opponent").alias("opp"), "gsis_id", pl.col("player").alias("name"), "position",
                                                       "offense_snaps", "offense_pct", "defense_snaps", "defense_pct", "st_snaps")
    return stamp(df, pl.col("kickoff") + LAG["snaps"])


def build(seasons, now, with_weather=True, weather_from=2022):
    """weather_from: first season to fetch weather for, or None for coming games only."""
    raw_games = with_site_playoffs(nflverse.read("games").filter(pl.col("season").is_in(list(seasons))), now, site_games())
    schedule, lines, results, gameday = games_tables(raw_games, now)
    kicks, kick = team_kickoffs(schedule), schedule.select("game_id", "kickoff")
    parts = {k: [] for k in ("plays", "player_week", "snaps", "injuries", "depth", "rosters", "ftn")}
    rosters = pl.concat([nflverse.read("rosters", s, ["team", "gsis_id", "espn_id", "full_name", "first_name", "last_name", "football_name"]) for s in seasons], how="vertical_relaxed")
    ids = IdMap(nflverse.read("players"), rosters)
    for s in seasons:
        plays = nflverse.read("pbp", s, PLAYS).join(kick, on="game_id", how="inner")
        parts["plays"].append(stamp(plays, pl.col("kickoff") + LAG["plays"]))
        week = nflverse.read("player_week", s).select("game_id", "player_id", "team", "opponent_team", "season", "week", "completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions",
            "sacks_suffered", "carries", "rushing_yards", "rushing_tds", "receptions", "targets", "receiving_yards", "receiving_tds", "receiving_air_yards", "receiving_yards_after_catch", "fg_made", "fg_att", "pat_made")
        parts["player_week"].append(stamp(week.rename({"player_id": "gsis_id", "opponent_team": "opp"}).join(kick, on="game_id", how="inner"), pl.col("kickoff") + LAG["player_week"]))
        parts["snaps"].append(snaps_table(nflverse.read("snaps", s), ids, kick))
        parts["injuries"].append(injuries_table(nflverse.read("injuries", s), kicks))
        parts["depth"].append(depth_table(nflverse.read("depth", s), kicks))
        parts["rosters"].append(roster_table(nflverse.read("rosters", s), kicks))
        if s >= 2022:
            f = nflverse.read("ftn", s).select(pl.col("nflverse_game_id").alias("game_id"), pl.col("nflverse_play_id").cast(pl.Float64).alias("play_id"), *FTN)
            parts["ftn"].append(stamp(f.join(kick, on="game_id", how="inner"), pl.col("kickoff") + LAG["ftn"]))
    parts = {k: pl.concat(v, how="vertical_relaxed") for k, v in parts.items()}
    gameday = real_starters(gameday, parts["plays"], parts["rosters"])
    store = Store({"schedule": schedule, "lines": lines, "results": results, "gameday": gameday, **parts})
    injuries, seen = store.table("injuries"), saved_injuries(kicks)
    if len(seen):
        who = injuries.select("game_id", "season", "week", "team", "gsis_id", "position", "full_name").unique(["game_id", "gsis_id"])
        seen = seen.join(who, on=["season", "week", "gsis_id"], how="inner").with_columns(pl.lit(False).alias("as_of_estimated"))
        store.put("injuries", pl.concat([without_repeats(injuries, seen), seen.select(injuries.columns)]))
    page = club_reports(kicks, ids)
    if page is not None:
        both = pl.concat([store.table("injuries"), page.select(injuries.columns)]).sort("as_of", maintain_order=True)
        store.put("injuries", both.with_columns(pl.col("report_primary_injury").forward_fill().over("game_id", "gsis_id")))
    store.put("prop_lines", prop_lines_table(ids))
    # A row we already hold cannot have become public later than now.
    for name, df in store.tables.items():
        store.put(name, df.with_columns(pl.min_horizontal("as_of", pl.lit(now).cast(AS_OF)).alias("as_of")))
    if with_weather:
        store.put("weather", weather.build(schedule.select("game_id", "season", "stadium_id", "kickoff"), now, weather_from))
    else:
        store.put("weather", pl.DataFrame(schema=weather.SCHEMA))
    return store


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default="2020-2026")
    ap.add_argument("--no-weather", action="store_true")
    ap.add_argument("--weather-from", type=int, default=2022, help="first season to fetch weather for")
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.seasons.split("-"))
    now = datetime.now(UTC).replace(microsecond=0)
    versions = nflverse.download(range(lo, hi + 1), hi)
    store = build(range(lo, hi + 1), now, not a.no_weather, a.weather_from)
    store.save()
    (store.root / "meta.json").write_text(json.dumps({"built": now.isoformat(), "seasons": a.seasons, "sources": versions}, indent=1, sort_keys=True))
    for name, df in store.tables.items():
        print(f"{name:12} {len(df):>9,} rows  {df['as_of'].min()}  to  {df['as_of'].max()}")


if __name__ == "__main__":
    main()
