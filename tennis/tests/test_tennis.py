"""Run: python -m pytest tennis/tests -q. No downloads needed."""
import math

from tennis import charting, feed, ratings
from tennis.surfaces import surface


def match(i, date, a, b, won=True, event="189-2026", tour="atp", sets=((6, 3), (6, 4)), stage="Round 1"):
    games = [[[x, None], [y, None]] if won else [[y, None], [x, None]] for x, y in sets]
    return {"id": str(i), "event": event, "name": "Test", "tour": tour, "date": date, "status": "STATUS_FINAL", "round": stage, "best": feed.best_of(tour, event, stage),
            "people": [{"id": a, "name": a, "flag": "", "won": won, "sets": [g[0] for g in games]}, {"id": b, "name": b, "flag": "", "won": not won, "sets": [g[1] for g in games]}]}


RANKS = ratings.Ranks({"atp": [("2026-01-05T08:00Z", {"1": [1, 9000], "2": [50, 900]}), ("2026-02-02T08:00Z", {"2": [1, 9500], "1": [2, 9000]})], "wta": []})
PARAMS = {"weights": [0.4, 0.7, 0.25], "five": 1.2, "first": 0.7}


def test_a_match_never_sees_its_own_result_or_later_ones():
    early = [match(1, "2026-01-10T10:00Z", "1", "2"), match(2, "2026-01-11T10:00Z", "1", "2")]
    rows, _ = ratings.walk(early, RANKS)
    changed, _ = ratings.walk([early[0], match(2, "2026-01-11T10:00Z", "1", "2", won=False), match(3, "2026-01-12T10:00Z", "2", "1")], RANKS)
    assert rows[0]["x"][:2] == [0, 0]
    assert rows[1]["x"] == changed[1]["x"] and rows[1]["x"][0] > 0


def test_rankings_count_only_once_published():
    assert RANKS.at("atp", "2026-01-01T00:00Z") == {}
    assert RANKS.at("atp", "2026-02-02T07:59Z")["1"][0] == 1
    assert RANKS.at("atp", "2026-02-02T08:00Z")["1"][0] == 2


def test_swapping_players_flips_the_chance():
    x, y = ratings.gaps(120, 60, 4, 30), ratings.gaps(-120, -60, 30, 4)
    for best in (3, 5):
        assert math.isclose(ratings.chance(PARAMS, x, best) + ratings.chance(PARAMS, y, best), 1)
    assert ratings.chance(PARAMS, x, 5) > ratings.chance(PARAMS, x, 3) > .5
    assert .5 < ratings.first_set(.8, .7) < .8


def test_best_of():
    assert feed.best_of("atp", "189-2026", "Round 1") == 5
    assert feed.best_of("atp", "189-2026", "Qualifying 1st Round") == 3
    assert feed.best_of("atp", "188-2026", "Qualifying Final") == 5
    assert feed.best_of("wta", "189-2026", "Final") == 3
    assert feed.best_of("atp", "411-2026", "Final") == 3


def test_courts():
    assert surface("172-2026") == "Clay" and surface("188-2026") == "Grass" and surface("154-2026") == "Hard"
    assert surface("49-2014") == "Clay" and surface("49-2026") == "Grass"
    assert surface("771-2021") == "Hard" and surface("771-2024") == "Clay"


def test_walkovers_and_byes_are_left_out():
    good = match(1, "2026-01-10T10:00Z", "1", "2")
    assert feed.usable(good)
    assert not feed.usable({**good, "status": "STATUS_WALKOVER"})
    assert not feed.usable(match(1, "2026-01-10T10:00Z", "-4", "2"))
    assert not feed.usable(match(1, "2026-01-10T10:00Z", "1", "2", sets=((0, 0),)))


def test_charts_find_their_match():
    m = match(7, "2026-01-12T10:00Z", "1", "2")
    m["people"][0]["name"], m["people"][1]["name"] = "Zheng Qinwen", "Iga Świątek"
    chart = {"tour": "atp", "date": "2026-01-10", "names": ["Iga Swiatek", "Qinwen Zheng"]}
    got = charting.link([chart, dict(chart, date="2025-01-10")], [m])
    assert got[0]["match"] == "7" and got[0]["ids"] == ["2", "1"]
    assert got[1]["match"] is None and got[1]["ids"] == ["2", "1"]
