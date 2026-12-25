"""Team effects, team strength and how they act on the engine."""
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from sim.engine import game as gm
from sim.models import strength, tables
from sim.models.league import League
from sim.models.teams import Effects, matchup
from sim.timeutil import UTC

START = datetime(2026, 9, 1, tzinfo=UTC)


@pytest.fixture(scope="module")
def league():
    return League()


def season(rng, off, dfn, home=0.0, weeks=17, per_game=60, noise=1.0):
    """Made-up results for eight teams with known offense and defense effects."""
    teams, rows = list(off), []
    for w in range(weeks):
        order = rng.permutation(teams)
        for h, a in zip(order[::2], order[1::2]):
            for o, d, at_home in ((h, a, 0.5), (a, h, -0.5)):
                z = off[o] + dfn[d] + home * at_home
                rows.append({"game_id": f"{w}{h}", "posteam": o, "defteam": d, "home_team": h, "season": 2026, "week": w + 1, "kickoff": START + timedelta(weeks=w), "r_x": z * per_game + rng.normal(0, noise * per_game ** 0.5), "w_x": float(per_game)})
    return pl.DataFrame(rows)


def test_effects_separate_offense_defense_and_home_field():
    rng = np.random.default_rng(1)
    teams = "ABCDEFGH"
    off, dfn = ({t: v for t, v in zip(teams, rng.normal(0, 0.3, 8))} for _ in range(2))
    e = Effects(season(rng, off, dfn, home=0.4, weeks=200, noise=0.3))
    o, d, h, drift = e.fit("x", 1e9, 2026, 1e9, 1, 1, 1)
    center = lambda v: np.array(v) - np.mean(v)
    assert np.allclose(center(o), center(list(off.values())), atol=0.05) and np.allclose(center(d), center(list(dfn.values())), atol=0.05)
    assert abs(h - 0.4) < 0.05


def test_effects_only_use_earlier_games_and_can_leave_a_side_out():
    rng = np.random.default_rng(2)
    flat = {t: 0.0 for t in "ABCDEFGH"}
    rows = season(rng, {**flat, "A": 1.0}, flat)
    e = Effects(rows)
    cut = e.when[(rows["week"] == 9).to_numpy()].min() - 0.01
    changed = Effects(rows.with_columns(pl.when(pl.col("week") >= 9).then(99.0).otherwise(pl.col("r_x")).alias("r_x")))
    assert all(np.array_equal(a, b) for a, b in zip(e.fit("x", cut, 2026, 16, 0.7, 50, 50), changed.fit("x", cut, 2026, 16, 0.7, 50, 50)))
    assert np.abs(e.fit("x", cut, 2026, 16, 0.7, 50, None)[1]).max() < 1e-3


def test_a_stronger_pull_means_smaller_effects():
    flat = {t: 0.0 for t in "ABCDEFGH"}
    e = Effects(season(np.random.default_rng(3), {**flat, "A": 1.0}, flat))
    light, heavy = (e.fit("x", 1e9, 2026, 1e9, 1, p, p)[0][0] for p in (10, 1000))
    assert 0 < heavy < light


def test_matchup_puts_each_defense_against_the_other_offense():
    fx = {"sack": {"off": {"H": 0.1, "A": 0.2}, "def": {"H": 1.0, "A": 2.0}, "home": 0.5, "drift": 10.0}}
    assert np.allclose(matchup(fx, "H", "A")["sack"], [10 + 0.1 + 2.0 + 0.25, 10 + 0.2 + 1.0 - 0.25])
    assert np.allclose(matchup(fx, "H", "A", neutral=True)["sack"], [12.1, 11.2])


def test_tilt():
    assert tables.tilt(0.3, 0) == 0.3 and abs(tables.tilt(0.5, np.log(3)) - 0.75) < 1e-12
    u = np.linspace(0.001, 0.999, 50)
    assert np.all(np.diff(tables.tilt(u, 1.0)) > 0) and np.all(tables.tilt(u, 1.0) > u) and tables.tilt(u, 5.0).max() < 1


def rate(log, off, top, bottom):
    m = log["off"] == off
    return (m & top).sum() / (m & bottom).sum()


@pytest.mark.parametrize("name, top, bottom", [
    ("sack", lambda l: l["kind"] == gm.SACK, lambda l: np.isin(l["kind"], [gm.PASS, gm.SACK, gm.SCRAMBLE])),
    ("complete", lambda l: l["result"] == gm.COMPLETE, lambda l: l["kind"] == gm.PASS),
    ("passes", lambda l: np.isin(l["kind"], [gm.PASS, gm.SACK, gm.SCRAMBLE]), lambda l: l["kind"] <= gm.SCRAMBLE),
    ("flag", lambda l: l["kind"] == gm.PENALTY, lambda l: l["down"] > 0)])
def test_a_shift_moves_only_that_offense(league, name, top, bottom):
    log = gm.Game(league, 3000, 5, shifts={name: np.array([0.5, 0.0])}).play()
    base = gm.Game(league, 3000, 5).play()
    home, away = (rate(log, s, top(log), bottom(log)) for s in (0, 1))
    normal = rate(base, 0, top(base), bottom(base))
    odds = lambda p: p / (1 - p)
    assert 0.3 < np.log(odds(home) / odds(normal)) < 0.7 and abs(np.log(odds(away) / odds(normal))) < 0.12


def test_slower_pace_means_fewer_plays(league):
    plays = [(gm.Game(league, 2000, 5, shifts={"pace": np.full(2, s)}).play()["kind"] <= gm.SCRAMBLE).sum() for s in (-0.6, 0.6)]
    assert plays[0] > 1.03 * plays[1]


def test_zero_shifts_change_nothing(league):
    a, b = gm.Game(league, 300, 9).play(), gm.Game(league, 300, 9, shifts={k: np.zeros(2) for k in ("passes", "sack", "run_yards", "pace", "go")}, wobble=False).play()
    assert np.mean(a["kind"][:20000] == b["kind"][:20000]) > 0.999


def test_anchor_reaches_the_target_for_each_game(league):
    targets = [(31.0, 14.0), (20.0, 24.0)]
    shifts, q = strength.anchor(league, [{}, {"passes": np.array([0.1, -0.1])}], targets, sims=3000)
    for s, want in zip(shifts, targets):
        g = gm.Game(league, 6000, 77, shifts=s)
        g.play()
        assert np.abs(g.score.mean(1) - want).max() < 0.8
    assert q[0][0] > 0 > q[0][1] and np.allclose(shifts[1]["passes"], [0.1, -0.1])


def test_expected_points_favor_the_better_and_the_home_team():
    rng = np.random.default_rng(4)
    rows = []
    for w in range(17):
        order = rng.permutation(list("ABCDEFGH"))
        for h, a in zip(order[::2], order[1::2]):
            for o, d in ((h, a), (a, h)):
                rows.append({"game_id": f"{w}{h}", "season": 2026, "week": w, "kickoff": START + timedelta(weeks=w), "home_team": h, "posteam": o, "defteam": d, "points": 22.0 + 10 * (o == "A") + 2 * (o == h)})
    s = strength.Strength(pl.DataFrame(rows).with_columns(pl.col("kickoff").cast(pl.Datetime("us", "UTC")))).rate(START + timedelta(weeks=18), 2026)
    h, a = s.expect("A", "B")
    assert h - a > 5 and s.expect("B", "C")[0] > s.expect("B", "C")[1] and abs(np.subtract(*s.expect("B", "C", neutral=True))) < 1.5
