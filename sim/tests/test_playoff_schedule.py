"""Playoff games in the store: taken from the site's schedule until nflverse has them. Run with: python -m pytest sim/tests"""
from datetime import datetime, timedelta

import polars as pl

from sim.ingest import build
from sim.timeutil import UTC

NOW = datetime(2027, 1, 11, 6, tzinfo=UTC)   # the night the regular season ended
KINDS = {"game_id": pl.String, "season": pl.Int32, "game_type": pl.String, "week": pl.Int32, "gameday": pl.String, "weekday": pl.String, "gametime": pl.String, "away_team": pl.String, "home_team": pl.String,
         "home_score": pl.Int32, "location": pl.String, "espn": pl.String, "away_rest": pl.Int32, "home_rest": pl.Int32, "div_game": pl.Int32, "roof": pl.String, "surface": pl.String, "stadium_id": pl.String,
         "stadium": pl.String, "spread_line": pl.Float64, "total_line": pl.Float64, "home_moneyline": pl.Int32, "away_moneyline": pl.Int32, "away_score": pl.Int32, "overtime": pl.Int32, "temp": pl.Int32, "wind": pl.Int32,
         "referee": pl.String, "home_qb_id": pl.String, "away_qb_id": pl.String}


def game(week, day, away, home, espn, kind="REG", **more):
    return {"game_id": f"2026_{week}_{away}_{home}", "season": 2026, "game_type": kind, "week": week, "gameday": day, "weekday": "Sunday", "gametime": "13:00", "away_team": away, "home_team": home, "location": "Home",
            "espn": espn, "away_rest": 7, "home_rest": 7, "div_game": 0, "roof": "outdoors", "surface": "grass", "stadium_id": home + "00", "stadium": home + " Field", **more}


def raw(*extra):
    rows = [game(17, "2027-01-03", "GB", "CHI", "1", div_game=1), game(17, "2027-01-02", "LA", "SEA", "2"), game(18, "2027-01-10", "CHI", "GB", "3", div_game=1), game(18, "2027-01-09", "SEA", "LA", "4", roof="dome"), *extra]
    return pl.DataFrame(rows, schema=KINDS)


def listed(espn, away, home, start="2027-01-17T01:15Z", **more):
    return {"id": espn, "startUtc": start, "statusName": "STATUS_SCHEDULED", "statusText": "1/16 - 8:15 PM EST", "away": {"abbr": away}, "home": {"abbr": home}, **more}


def test_a_playoff_game_nflverse_lacks_is_taken_from_the_site():
    out = build.with_site_playoffs(raw(), NOW, {19: [listed("9", "GB", "CHI"), listed("8", "LAR", "SEA", "2027-01-18T01:15Z")]})
    new = {r["game_id"]: r for r in out.filter(pl.col("week") == 19).iter_rows(named=True)}
    assert set(new) == {"2026_19_GB_CHI", "2026_19_LA_SEA"} and out.schema == raw().schema
    g = new["2026_19_GB_CHI"]
    assert (g["game_type"], g["gameday"], g["gametime"], g["weekday"], g["espn"]) == ("WC", "2027-01-16", "20:15", "Saturday", "9")   # Eastern, as nflverse writes them
    assert (g["home_rest"], g["away_rest"], g["div_game"], g["stadium_id"], g["roof"]) == (6, 6, 1, "CHI00", "outdoors")   # both played each other six days before; Chicago was last at home in week 17
    assert (new["2026_19_LA_SEA"]["home_rest"], new["2026_19_LA_SEA"]["away_rest"], new["2026_19_LA_SEA"]["div_game"]) == (8, 8, 0)
    schedule, *_ = build.games_tables(out, NOW)
    known = schedule.filter(pl.col("week") == 19)
    assert len(known) == 2 and (known["as_of"] <= NOW).all() and (known["kickoff"] - known["as_of"] > timedelta(days=5)).all()


def test_games_without_a_time_or_teams_we_know_are_left_alone():
    weeks = {19: [listed("9", "GB", "CHI", timeTbd=True), listed("8", "LAR", "SEA", statusText="TBD"), listed("7", "GB", "CHI", "2027-01-10T18:00Z"), listed("6", "GB", "XXX")],
             22: [listed("5", "GB", "SEA", "2027-02-14T23:30Z")]}
    assert build.with_site_playoffs(raw(), NOW, weeks).equals(raw()) and build.with_site_playoffs(raw(), NOW, {}).equals(raw())


def test_a_game_nflverse_has_is_kept_and_only_gets_a_missing_espn_id():
    theirs, bare = game(19, "2027-01-16", "GB", "CHI", "77", "WC", gametime="20:00"), game(19, "2027-01-17", "LA", "SEA", None, "WC")
    out = build.with_site_playoffs(raw(theirs, bare), NOW, {19: [listed("9", "GB", "CHI"), listed("8", "LAR", "SEA", "2027-01-18T01:15Z")]})
    assert len(out) == 6 and dict(out.filter(pl.col("week") == 19).select("game_id", "espn").iter_rows()) == {"2026_19_GB_CHI": "77", "2026_19_LA_SEA": "8"}
    assert out.filter(pl.col("game_id") == "2026_19_GB_CHI")["gametime"][0] == "20:00"
