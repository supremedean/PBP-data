import numpy as np
import polars as pl
import pytest

from sim.calibrate import misses

USUAL = pl.DataFrame({"gsis_id": ["pocket", "runner", "new", "middle"], "history": [20, 20, 4, 9], "usual_rush_yards": [2.0, 40.0, 1.0, 14.0]})


def test_factors_follow_usual_yards_and_need_games():
    assert misses.quarterbacks(USUAL) == {"pocket": {"RUSHY": .6, "LONGRUSH": .65}, "runner": {"RUSHY": 1.0, "LONGRUSH": 1.0}, "middle": {"RUSHY": .9, "LONGRUSH": 1.0}}


def test_only_starting_quarterbacks_and_tight_ends_are_marked():
    players = [{"id": i, "team": t, "pos": p} for i, t, p in (("pocket", "home", "QB"), ("runner", "home", "QB"), ("x", "home", "TE"), ("y", "home", "WR"), ("new", "away", "QB"))]
    misses.mark(players, USUAL)
    assert [p.get("factors") for p in players] == [{"RUSHY": .6, "LONGRUSH": .65}, None, {"LONGREC": .92}, None, {}]


def test_a_book_line_on_the_longest_rush_spares_only_that():
    players = [{"id": i, "team": t, "pos": "QB"} for i, t in (("pocket", "home"), ("middle", "away"))]
    misses.mark(players, USUAL)
    misses.spare(players, {("pocket", "LONGRUSH"): {}, ("middle", "RUSHY"): {}})
    assert [p["factors"] for p in players] == [{"RUSHY": .6}, {"RUSHY": .9, "LONGRUSH": 1.0}]


def test_correct_changes_only_the_marked_stats():
    stats = {"RUSHY": np.array([[10, -1, 0], [50, 60, 70]]), "LONGREC": np.array([[0, 0, 0], [0, 10, 40]]), "RUSH": np.ones((2, 3), int)}
    players = [{"factors": {"RUSHY": .6}}, {"factors": {"LONGREC": .92}}]
    out = misses.correct(stats, players)
    assert out["RUSHY"].tolist() == [[6, -1, 0], [50, 60, 70]] and out["LONGREC"].tolist() == [[0, 0, 0], [0, 9, 37]] and out["RUSHY"].dtype == np.int64
    assert out["RUSH"] is stats["RUSH"] and stats["RUSHY"][0, 0] == 10
    assert misses.correct({"RUSHY": np.array([10., 60.])}, players)["RUSHY"] == pytest.approx([6, 60])
