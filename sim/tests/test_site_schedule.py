"""Playoff handling in the schedule update. Run with: python -m pytest sim/tests"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import fetch_and_build as fb


def event(gid, home, away, time_valid=True, date="2027-01-16T21:30Z"):
    side = lambda where, team: {"homeAway": where, "score": "0", "team": {"id": team[0], "abbreviation": team[1], "displayName": team[1]}}
    return {"id": gid, "date": date, "status": {"type": {"name": "STATUS_SCHEDULED", "shortDetail": "TBD"}},
            "competitions": [{"timeValid": time_valid, "competitors": [side("home", home), side("away", away)]}]}


def test_week_query_switches_to_the_postseason_after_week_18():
    assert fb.nfl_week_query(18) == "seasontype=2&week=18"
    assert fb.nfl_week_query(19) == "seasontype=3&week=1"
    assert fb.nfl_week_query(22) == "seasontype=3&week=4"


def test_games_without_named_teams_are_left_out():
    events = [event("1", ("-1", "TBD"), ("-2", "TBD")), event("2", ("3", "CHI"), ("-2", "TBD")), event("3", ("3", "CHI"), ("9", "GB"))]
    assert [g["id"] for g in fb.parse_nfl_week(events, 19, {})] == ["3"]


def test_playoff_game_without_a_set_time_is_marked():
    games = fb.parse_nfl_week([event("1", ("3", "CHI"), ("9", "GB"), time_valid=False), event("2", ("21", "PHI"), ("25", "SF"))], 19, {})
    assert {g["id"]: g.get("timeTbd") for g in games} == {"1": True, "2": None}


def test_regular_season_games_are_unchanged_and_sorted():
    events = [event("b", ("3", "CHI"), ("9", "GB"), time_valid=False, date="2027-01-10T21:00Z"), event("a", ("21", "PHI"), ("25", "SF"), date="2027-01-10T18:00Z")]
    games = fb.parse_nfl_week(events, 18, {})
    assert [g["id"] for g in games] == ["a", "b"] and not any("timeTbd" in g for g in games)
