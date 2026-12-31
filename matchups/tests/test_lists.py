"""The Matchups lists: scores, shrinking, explanations and the average opponent."""
import json

import pytest

from matchups import lists, neutral


def row(**k):
    return {"game": "g", "id": "1", "name": "A", "team": "home", "pos": "RB", "p_play": 1., "avg": {"RUSHY": 60., "RUSH": 14., "TGT": 3.}, "with": {"RUSHY": 72., "RUSH": 15.4, "TGT": 3.}, **k}


@pytest.fixture
def tested(monkeypatch):
    t = {"nfl": {"RUSHY": {"share": .5, "proof": 5., "spread": .1, "least": 25, "pos": ["RB"]}, "RUSH": {"share": 1., "proof": 1.9, "spread": .06, "least": 7}}}
    monkeypatch.setattr(lists, "TESTED", t)
    return t


def about(r):
    return {"run_yards": (4.9, 2)}, lists.NFL_FACTS, lists.NFL_WORDS, 32


def test_a_change_is_shrunk_and_its_parts_agree_with_it(tested):
    (x,) = lists.listed("nfl", [row()], about)
    assert x["change"] == .1 and x["vs"] == 66 and x["score"] > 80
    assert x["why"] == ["Carries +5%, yards per carry +5%"]
    assert x["against"] == ["allows 4.9 yards per run (2nd most)"] and x["confidence"] == "High"


def test_who_is_left_out(tested):
    assert not lists.listed("nfl", [row(p_play=.4), row(pos="QB"), row(avg={"RUSHY": 20.}, **{"with": {"RUSHY": 30.}})], about)
    assert {x["stat"] for x in lists.listed("nfl", [row()], about)} == {"RUSHY"}  # carries lack proof here


def test_a_doubtful_player_loses_a_level(tested):
    assert lists.listed("nfl", [row(p_play=.7)], about)[0]["confidence"] == "Moderate"
    assert [lists.confidence(p, 1) for p in (2, 3, 4)] == ["Low", "Moderate", "High"] and lists.confidence(2, .6) == "Low"


def test_facts_only_when_they_fit():
    say = lambda up, rank: lists.facts("RUSHY", up, {"run_yards": (4.9, rank)}, lists.NFL_FACTS, lists.NFL_WORDS, 32)
    assert say(True, 1) == ["allows 4.9 yards per run (most)"] and say(False, 32) == ["allows 4.9 yards per run (fewest)"]
    assert say(False, 1) == say(True, 32) == say(True, 16) == []
    sacks = lambda up, rank: lists.facts("PASSY", up, {"sacks": (.08, rank)}, lists.NFL_FACTS, lists.NFL_WORDS, 32)
    assert sacks(False, 3) == ["gets a sack on 8% of pass plays (3rd most)"] and sacks(True, 3) == []
    assert lists.facts("AST", False, {"ast": (.08, 29)}, lists.NBA_FACTS, lists.NBA_WORDS, 30) == ["allows 8% fewer assists than average (2nd fewest)"]


def test_the_average_opponent_keeps_his_own_team():
    class Models:
        def shifts(self, games, seed=0):
            return games
    m = neutral.average_opponent(Models)()
    seen = {}
    for m.swap in (None, "home", "away"):
        seen[m.swap] = m.shifts([("BUF", "NE", False)])[0]
    assert seen == {None: ("BUF", "NE", False), "home": ("BUF", "AVG", False), "away": ("AVG", "NE", False)}


def test_every_market_shown_was_tested():
    t = json.loads((lists.ROOT / "matchups" / "tested.json").read_text())
    assert set(t["nfl"]) <= set(neutral.NFL) and set(t["nba"]) <= {"PTS", "REB", "AST", "3PM", "BLK", "PRA"}
    for league in t:
        assert all(x["spread"] > 0 and x["least"] > 0 for x in t[league].values())
