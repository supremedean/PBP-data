from datetime import datetime, timezone

import numpy as np
import pytest

from openers import nfl

U = timezone.utc
TUE = datetime(2026, 12, 29, 15, 0, tzinfo=U)       # 10 am Eastern
THU17, SUN17 = datetime(2027, 1, 1, 1, 15, tzinfo=U), datetime(2027, 1, 3, 18, tzinfo=U)
WK18, WK19 = datetime(2027, 1, 10, 5, tzinfo=U), datetime(2027, 1, 16, 21, tzinfo=U)
GAMES = {"a": THU17, "b": SUN17, "c": WK18, "d": WK19}


def test_tuesday_makes_this_weeks_props_and_next_weeks_market():
    assert nfl.due(TUE, GAMES) == {"a": ["market", "props"], "b": ["market", "props"], "c": ["market"]}
    assert nfl.due(TUE, GAMES, {"a": {"market", "props"}, "b": {"market"}, "c": {"market"}}) == {"b": ["props"]}


def test_only_around_tuesday():
    assert nfl.due(TUE.replace(hour=14), GAMES) == {}                       # last Tuesday is too long ago
    assert "a" in nfl.due(TUE.replace(day=30), GAMES)                       # a late start catches up
    assert nfl.due(TUE.replace(day=31, hour=16), GAMES) == {}
    assert nfl.tuesday(datetime(2026, 9, 15, 14, tzinfo=U)) == datetime(2026, 9, 15, 14, tzinfo=U)      # summer time


def test_started_games_are_left_out():
    assert "a" not in nfl.due(TUE, {"a": TUE})


def test_half_splits_most_evenly():
    x = np.array([0] * 30 + [1] * 30 + [2] * 40)
    assert nfl.half(x) == (1.5, .4) or nfl.half(x) == (.5, .7)
    assert nfl.half(np.arange(100))[0] == 49.5


def test_spread_is_written_from_the_home_side():
    rng = np.random.default_rng(0)
    home, away = rng.poisson(27, 5000), rng.poisson(20, 5000)
    m = nfl.market(np.stack([home, away]))
    line, cover, mean, rungs = m["SPREAD"].values()
    assert -8 <= line <= -6 and mean == pytest.approx(-7, abs=.3) and m["ML"]["over"] > .7
    assert cover == pytest.approx(((home - away) > -line).mean(), abs=1e-4)
    assert [r[0] for r in rungs] == sorted(r[0] for r in rungs) and rungs[0][1] < rungs[-1][1]      # more points for home, more covers


def test_market_ladder_has_every_half_point():
    x = np.random.default_rng(1).integers(-30, 31, 5000)
    lines = [r[0] for r in nfl.ladder(x, 99)]
    assert np.diff(lines).tolist() == [1] * (len(lines) - 1)                # 3 and 7 are common margins, so none may be skipped
    assert len(nfl.ladder(np.arange(400))) <= 33


def test_props_count_only_games_he_plays_and_skip_unlikely_ones():
    sims = 1000
    players = [{"id": "q", "name": "Q", "team": "A", "pos": "QB"}, {"id": "w", "name": "W", "team": "A", "pos": "WR"}, {"id": "x", "name": "X", "team": "A", "pos": "WR"}]
    zero = np.zeros((3, sims), int)
    stats = {k: zero.copy() for k in ("PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "TD", "FGM", "KPTS")}
    stats["PASSY"][0] = 250
    snaps = np.ones((3, sims), int)
    snaps[1, :400], snaps[2, :600] = 0, 0
    stats["RECY"][1, 400:], stats["RECY"][2, 600:] = 60, 60
    rows = {(r["player"], r["stat"]): r for r in nfl.props(players, stats, snaps)}
    assert rows["w", "RECY"]["avg"] == 60 and ("x", "RECY") not in rows
    assert ("q", "PASSRUSHY") in rows and ("w", "PASSRUSHY") not in rows


def test_a_saved_part_is_not_made_again(monkeypatch):
    monkeypatch.setattr(nfl, "coming", lambda *a: GAMES)
    monkeypatch.setattr(nfl, "build", lambda at: pytest.fail("built for nothing"))
    row = {"line": 1}
    have = {k: {"espn": k, "market": {"TOTAL": row}, "props": [row] if k != "c" else []} for k in "abc"}
    assert nfl.make(TUE, have) == []
