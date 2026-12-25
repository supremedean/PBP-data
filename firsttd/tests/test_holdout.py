"""The one-time final test: what it refuses, and that it judges fairly on made-up games."""
import json
from datetime import timedelta

import numpy as np
import polars as pl
import pytest

from firsttd import backtest as bt
from firsttd import holdout as ho
from firsttd import market, odds
from firsttd.tests.test_backtest import league
from sim.timeutil import UTC, iso, utc

NOW = utc("2026-12-25T12:00:00Z")


@pytest.fixture
def repo(tmp_path):
    for name in ("firsttd/a.py", "firsttd/params/blend.json", "sim/features/scoring.py", "sim/params/scoring.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("1")
    return tmp_path


def test_it_refuses_until_frozen_unchanged_finished_and_never_twice(repo):
    path, result = repo / "firsttd" / "params" / "frozen.json", repo / "result.json"
    call = lambda n=285: ho.ready(n, path, result, repo)
    with pytest.raises(SystemExit, match="Nothing is frozen"):
        call()
    ho.freeze(NOW, path, result, repo)
    assert call() == NOW and json.loads(path.read_text())["win_condition"] == ho.WIN
    with pytest.raises(SystemExit, match="not over: 240"):
        call(240)
    for name in ("firsttd/a.py", "firsttd/params/blend.json", "sim/params/scoring.json"):
        (repo / name).write_text("2")
        with pytest.raises(SystemExit, match="Changed since the freeze: " + name):
            call()
        (repo / name).write_text("1")
    (repo / "firsttd" / "new.py").write_text("")
    with pytest.raises(SystemExit, match="new.py"):
        call()
    (repo / "firsttd" / "new.py").unlink()
    result.write_text("{}")
    with pytest.raises(SystemExit, match="already been run"):
        call()
    with pytest.raises(SystemExit, match="already been run"):
        ho.freeze(NOW, path, result, repo)


def test_the_freeze_covers_everything_that_makes_a_prediction():
    kept = set(ho.fingerprint())
    assert {"firsttd/team.py", "firsttd/joint.py", "firsttd/blend.py", "firsttd/market.py", "firsttd/holdout.py", "firsttd/params/blend.json", "firsttd/params/calibration.json", "sim/features/scoring.py", "sim/params/scoring.json"} <= kept
    assert "firsttd/params/frozen.json" not in kept


@pytest.fixture(scope="module")
def world():
    """300 games where the forecast is the truth, a sharp book for the first 200, and three rivals."""
    games, rows = league(5, 100)
    f = bt.forecast(games, rows)
    saved, g = {}, rows["g"].to_numpy()
    for i, r in enumerate(games.head(200).iter_rows(named=True)):
        at = np.flatnonzero(g == i)
        prices = {rows["gsis_id"][int(k)]: market.from_decimal(max(1 / min(f["game"][k] * 1.2, .9), 1.02)) for k in at if rows["gsis_id"][int(k)]}
        odds.add(saved, r["game_id"], r["kickoff"], "a", "first", prices, r["kickoff"] - timedelta(hours=3))
    return games, rows, f, saved


def test_blended_games_keep_the_rules(world):
    games, rows, f, saved = world
    mine, theirs, has, boards = ho.with_prices(games, rows, f, saved, .4)
    assert has.sum() > 150 and not has[200:].any() and len(boards) == 200
    assert ho.in_order(games, rows, mine) and ho.in_order(games, rows, theirs)
    assert np.allclose(mine["game"][rows["g"].to_numpy() >= 200], f["game"][rows["g"].to_numpy() >= 200])
    bad = {**mine, "team": mine["game"] * .9}
    assert not ho.in_order(games, rows, bad)


def test_weight_zero_ties_the_market_exactly(world):
    games, rows, f, saved = world
    mine, theirs, has, _ = ho.with_prices(games, rows, f, saved, 0.0)
    out = ho.judge(games, rows, mine, theirs, has, {}, np.ones(len(games), bool), True)
    assert out["market"]["difference"] == [0, 0, 0] and out["conditions"][1] is True


def test_all_five_conditions_are_needed(world):
    games, rows, f, saved = world
    mine, theirs, has, _ = ho.with_prices(games, rows, f, saved, 0.0)
    p, everyone = bt.actual(games, rows, mine)[0], np.ones(len(games), bool)
    worse = {m: dict(zip(games["game_id"], p * .5)) for m in "ABC"}
    judge = lambda others, tests=True, keep=everyone: ho.judge(games, rows, mine, theirs, has, others, keep, tests)
    good = judge(worse)
    assert good["conditions"][0] is True and good["against"]["A"]["difference"][2] < 0
    assert judge({**worse, "B": dict(zip(games["game_id"], p * 1.1))})["conditions"][0] is False
    assert judge({"A": worse["A"]})["conditions"][0] is None and judge({"A": worse["A"]})["passed"] is False
    assert judge(worse, tests=False)["passed"] is False
    assert judge(worse, keep=~everyone) == {"games": 0}
    assert judge(worse, keep=~has)["conditions"][1] is None


def test_bets_use_the_early_price_and_need_two_points(world):
    games, rows, f, saved = world
    everyone = np.ones(len(games), bool)
    _, theirs, _, boards = ho.with_prices(games, rows, f, saved, 0.0, hours=1.0)
    assert ho.bets(games, rows, theirs, boards, theirs, everyone)["bets"] < 200
    keen = {**f, "game": np.minimum(f["game"] * 2, .95)}
    out = ho.bets(games, rows, keen, boards, theirs, everyone)
    assert out["bets"] > 500 and out["closing_line_value"][0] < 0 and out["roi"][1] < 1 / 1.2 - 1 + .1


def test_rivals_are_read_by_what_happened(tmp_path):
    rows = [{"game_id": g, "season": s, "model": m, "p_first_td": p, "is_first_td": hit} for g, s, m, p, hit in (("x", 2026, "A", .2, 1), ("x", 2026, "A", .3, 0), ("x", 2026, "B", .1, 1), ("y", 2025, "A", .4, 1))]
    pl.DataFrame(rows).write_csv(tmp_path / "r.csv")
    assert ho.rivals(tmp_path / "r.csv") == {"A": {"x": .2}, "B": {"x": .1}}
