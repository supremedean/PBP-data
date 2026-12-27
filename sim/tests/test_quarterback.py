import numpy as np
import polars as pl
import pytest

from sim.calibrate import quarterback as qb

USUAL = pl.DataFrame({"gsis_id": ["pocket", "runner", "new", "middle"], "history": [20, 20, 4, 9], "usual_rush_yards": [2.0, 40.0, 1.0, 14.0]})


def test_factors_follow_usual_yards_and_need_games():
    assert qb.factors(USUAL) == {"pocket": .6, "runner": 1.05, "middle": .9}


def test_only_the_starter_is_marked():
    players = [{"id": i, "team": t, "pos": p} for i, t, p in (("pocket", "home", "QB"), ("runner", "home", "QB"), ("x", "home", "RB"), ("new", "away", "QB"))]
    qb.mark(players, USUAL)
    assert [p.get("run_factor") for p in players] == [.6, None, None, 1.0]


def test_correct_changes_rushing_yards_only():
    stats = {"RUSHY": np.array([[10, -1, 0], [50, 60, 70]]), "RUSH": np.ones((2, 3), int), "LONGRUSH": np.full((2, 3), 9)}
    players = [{"run_factor": .6}, {}]
    out = qb.correct(stats, players)
    assert out["RUSHY"].tolist() == [[6, -1, 0], [50, 60, 70]] and out["RUSHY"].dtype == np.int64
    assert out["RUSH"] is stats["RUSH"] and out["LONGRUSH"] is stats["LONGRUSH"] and stats["RUSHY"][0, 0] == 10
    assert qb.correct({"RUSHY": np.array([10., 60.])}, players)["RUSHY"] == pytest.approx([6, 60])
