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


def test_the_super_bowl_is_looked_for_past_a_pro_bowl_week():
    assert fb.nfl_week_queries(21) == ["seasontype=3&week=3"]
    assert fb.nfl_week_queries(22) == ["seasontype=3&week=4", "seasontype=3&week=5"]
    pro_bowl, super_bowl = event("1", ("31", "AFC"), ("32", "NFC")), event("2", ("17", "NE"), ("26", "SEA"))
    assert [g["id"] for g in fb.parse_nfl_week([pro_bowl, super_bowl], 22, {})] == ["2"]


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


def test_a_bowl_gets_its_score_and_keeps_its_name(monkeypatch):
    team = lambda i, a: {"id": i, "abbr": a, "name": a, "color": "#000", "score": 0, "ls": [], "rec": "", "rank": None, "conf": "SEC"}
    old = {"id": "7", "startUtc": "2026-12-24T19:30Z", "statusName": "STATUS_SCHEDULED", "note": "Some Bowl", "away": team("1", "AAA"), "home": team("2", "BBB")}
    data = {"cfbWeeks": {"Bowls": [old]}}
    side = lambda i, a, where, score: {"homeAway": where, "score": score, "team": {"id": i, "abbreviation": a}}
    feed = {"events": [{"id": "7", "date": "2026-12-24T19:30Z", "status": {"type": {"name": "STATUS_FINAL", "shortDetail": "Final"}},
                        "competitions": [{"competitors": [side("1", "AAA", "away", "34"), side("2", "BBB", "home", "26")]}]}]}
    monkeypatch.setattr(fb, "fetch_json", lambda url, retries=3: feed)
    fb.refresh_bowls(data, {})
    game = data["cfbWeeks"]["Bowls"][0]
    assert (game["statusName"], game["away"]["score"], game["note"], game["confs"]) == ("STATUS_FINAL", 34, "Some Bowl", ["SEC"])


def test_a_game_espn_did_not_answer_for_is_told_apart_from_one_without_odds(monkeypatch):
    def fetch(url, retries=3):
        if "/1/" in url:
            raise TimeoutError
        return {"items": []}
    monkeypatch.setattr(fb, "fetch_json", fetch)
    failed = set()
    assert fb.backfill_missing_odds([("football", "nfl", {"id": "1"}), ("football", "nfl", {"id": "2"})], failed) == 0
    assert failed == {"1"}
