"""Game rules, invariants on every simulated play, and reproducibility. Uses the committed league parameters."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from sim.engine import game as gm
from sim.models import situation as sit
from sim.models import tables
from sim.models.league import PATH, League

GOLDEN = Path(__file__).with_name("golden.json")


@pytest.fixture(scope="module")
def league():
    return League()


def run(league, sims=3000, seed=7, playoff=False):
    g = gm.Game(league, sims, seed, playoff)
    log = g.play()
    order = np.lexsort((log["step"], log["sim"]))
    return g, {k: v[order].astype(np.int64) for k, v in log.items()}


@pytest.fixture(scope="module", params=[False, True], ids=["regular", "playoff"])
def played(request, league):
    return run(league, playoff=request.param)


def pairs(log):
    """True where a row and the one before it belong to the same game."""
    return np.r_[False, log["sim"][1:] == log["sim"][:-1]]


# -- invariants on every play ------------------------------------------------------------------------------------

def test_scores_only_change_by_legal_amounts(played):
    g, log = played
    same = pairs(log)
    for side, other in (("home", "away"), ("away", "home")):
        before = np.where(same, np.roll(log[side], 1), 0)
        gain = log[side] - before
        assert set(np.unique(gain)) <= {0, 2, 3, 6, 7, 8}
        assert not np.any((gain > 0) & (log[other] != np.where(same, np.roll(log[other], 1), 0)))
    points = np.select([log["scored"] == gm.THREE, log["scored"] == gm.SAFETY, log["scored"] > 0], [3, 2, 6 + log["try_points"]], 0)
    assert np.array_equal(np.bincount(log["sim"], points, minlength=g.n), g.score.sum(0))


def test_clock_never_runs_backwards(played):
    g, log = played
    same = pairs(log)
    assert np.all(log["end_clock"] <= log["clock"]) and np.all(log["end_clock"] >= 0)
    period = np.select([log["qtr"] <= 2, log["qtr"] <= 4], [1, 2], log["qtr"])
    on = same & (period == np.roll(period, 1))
    assert np.all(log["clock"][on] == np.roll(log["end_clock"], 1)[on])
    assert np.all(log["qtr"][same] >= np.roll(log["qtr"], 1)[same])
    # Each half starts full and is played to zero.
    first = same & (period != np.roll(period, 1))
    assert np.all(np.roll(log["end_clock"], 1)[first] == 0)
    assert np.all(log["clock"][first & (log["qtr"] == 3)] == 1800)
    first_or_third = np.isin(log["qtr"], [1, 3])
    assert np.all(log["clock"][first_or_third] > 900) and np.all(log["clock"][np.isin(log["qtr"], [2, 4])] <= 900)


def test_downs_distance_and_timeouts_stay_legal(played):
    g, log = played
    snap = log["down"] > 0
    assert log["down"].max() == 4 and np.all((log["yl"][snap] >= 1) & (log["yl"][snap] <= 99))
    assert np.all((log["togo"][snap] >= 1) & (log["togo"][snap] <= log["yl"][snap]))
    assert min(log["to_off"].min(), log["to_def"].min()) >= 0 and max(log["to_off"].max(), log["to_def"].max()) <= 3


def test_yards_move_the_ball(played):
    """On ordinary plays the next snap starts exactly where the yards say, on the right down."""
    g, log = played
    i = np.flatnonzero(pairs(log)[1:] & (log["kind"][:-1] <= gm.SPIKE) & (log["scored"][:-1] == 0) & (log["off"][:-1] == log["off"][1:]) & (log["down"][1:] > 0) & ~np.isin(log["result"][:-1], [gm.INTERCEPTED, gm.FUMBLE_LOST]))
    moved = log["yl"][i] - log["yl"][i + 1] == log["yards"][i]
    assert moved.mean() > 0.97  # the rest had penalty yards added
    i = i[moved]
    made = log["yards"][i] >= log["togo"][i]
    assert np.all(log["down"][i + 1][made] == 1)
    plain = ~made & (log["down"][i + 1] != 1)
    assert np.mean(log["down"][i + 1][plain] == log["down"][i][plain] + 1) > 0.999
    assert np.mean(log["togo"][i + 1][plain] == log["togo"][i][plain] - log["yards"][i][plain]) > 0.999


def test_a_failed_fourth_down_gives_the_ball_away(played):
    g, log = played
    short = np.flatnonzero((log["down"] == 4) & (log["kind"] == gm.RUN) & (log["yards"] < log["togo"]) & (log["scored"] == 0) & (log["result"] == gm.PLAIN) & (log["end_clock"] > 0))
    turned = log["off"][short] != log["off"][short + 1]
    assert turned.mean() > 0.97
    s = short[turned]
    assert np.mean(log["yl"][s + 1] == 100 - log["yl"][s] + log["yards"][s]) > 0.99


# -- endings -----------------------------------------------------------------------------------------------------

def test_regular_season_games_can_tie_and_playoff_games_cannot(league):
    g, log = run(league, 8000, 3)
    tied = g.score[0] == g.score[1]
    assert 0 < tied.mean() < 0.03 and np.all(g.qtr[tied] == 5) and g.qtr.max() == 5
    g, _ = run(league, 8000, 3, playoff=True)
    assert not np.any(g.score[0] == g.score[1])


def in_overtime(league, sims=2000, playoff=False, clock=600):
    g = gm.Game(league, sims, 11, playoff)
    g.qtr[:], g.clock[:], g.kick[:], g.off[:] = 5, clock, 0, 0
    g.down[:], g.togo[:], g.yl[:] = 1, 10, 60
    return g, np.arange(sims)


def score(g, i, team, points, ended=True, defense=False):
    g.score[team, i] += points
    g.finish(i, np.full(len(i), ended), np.full(len(i), defense))


def test_both_teams_get_the_ball_in_overtime(league):
    g, i = in_overtime(league)
    score(g, i, 0, 7)
    assert not g.over.any()          # an opening touchdown does not end it
    score(g, i[:1000], 1, 7)
    assert not g.over.any()          # answered, so it is sudden death now
    g.finish(i[1000:], np.ones(1000, bool), np.zeros(1000, bool))
    assert g.over[1000:].all()       # the answer failed
    score(g, i[:1000], 0, 3)
    assert g.over.all()


def test_a_defensive_score_on_the_first_overtime_drive_wins(league):
    g, i = in_overtime(league)
    score(g, i, 1, 2, defense=True)
    assert g.over.all()


def test_overtime_clock_running_out(league):
    g, i = in_overtime(league, clock=0)
    score(g, i, 0, 3)
    assert g.over.all()              # regular season: the opening drive used the whole period
    g, i = in_overtime(league, playoff=True, clock=0)
    score(g, i, 0, 3)
    assert not g.over.any() and np.all(g.qtr == 6) and np.all(g.clock == 900)  # playoffs: the other team still gets its drive


def test_no_try_when_it_cannot_matter(league):
    g = gm.Game(league, 4, 1)
    g.qtr[:], g.clock[:] = 4, 0
    g.score[:] = [[20, 20, 20, 20], [21, 26, 27, 40]]   # after six: up 5, level, down 1, down 14
    i, sure = np.arange(4), np.zeros((2, 4))            # zeros mean the try is made
    got = g.touchdown(i, np.zeros(4, int), sure)
    assert got[0] == 0 and got[1] > 0 and got[2] > 0 and got[3] == 0


def test_two_minute_warning_and_quarter_breaks(league):
    g = gm.Game(league, 5, 1)
    i = np.arange(5)
    g.qtr[:] = [2, 2, 4, 1, 3]
    g.clock[:] = [130, 123, 121, 905, 1000]
    g.moving[:] = True
    g.spend(i, np.array([40, 40, 40, 40, 40]), np.array([5, 6, 5, 5, 5]))
    assert g.clock.tolist() == [120, 117, 116, 900, 960]   # stops at 2:00, or when a live ball is dead after it
    assert g.qtr.tolist() == [2, 2, 4, 2, 3]
    assert g.moving.tolist() == [False, False, False, False, True]


def test_safety_gives_two_points_and_the_ball(league):
    _, log = run(league, 20000, 5)
    s = np.flatnonzero((log["scored"] == gm.SAFETY) & (log["end_clock"] > 0) & (log["qtr"] <= 4))
    assert len(s) > 100
    side = log["off"][s]
    before = np.where(side == 0, log["away"][s - 1], log["home"][s - 1])
    after = np.where(side == 0, log["away"][s], log["home"][s])
    assert np.all(after - before == 2)
    n = s + 1
    n = n[log["qtr"][n] <= 4]
    assert np.mean(log["kind"][n] == gm.FREE_KICK) > 0.98
    kick = log["kind"][s + 1] == gm.FREE_KICK
    assert np.all(log["off"][(s + 1)[kick]] == 1 - side[kick])


def test_the_other_team_receives_after_halftime(played):
    g, log = played
    start = np.flatnonzero(np.r_[True, log["sim"][1:] != log["sim"][:-1]])
    third = np.flatnonzero(pairs(log) & (log["qtr"] == 3) & (np.roll(log["qtr"], 1) < 3))
    assert len(third) == g.n and np.all(log["off"][third] == 1 - log["off"][start])


def test_the_pull_on_leads_is_late_even_and_capped(league):
    g = gm.Game(league, 5, 1, shifts={"complete": np.array([0.1, 0.0])}, wobble=False)
    g.score[0], g.qtr[:] = [10, 10, 40, 0, 0], [3, 4, 4, 4, 5]
    i, step = np.arange(5), gm.PULL * gm.QUALITY["complete"]
    assert gm.PULL > 0
    np.testing.assert_allclose(g.shift("complete", np.zeros(5, int), i), 0.1 - step * np.array([0, 10, gm.PULL_CAP, 0, 0]))
    np.testing.assert_allclose(g.shift("complete", np.ones(5, int), i), step * np.array([0, 10, gm.PULL_CAP, 0, 0]))
    assert np.all(g.shift("punt", np.zeros(5, int), i) == 0)


# -- reproducibility ---------------------------------------------------------------------------------------------

def digest(league, sims=500, seed=42):
    log = gm.Game(league, sims, seed).play()
    return hashlib.sha256(b"".join(log[k].tobytes() for k in gm.FIELDS)).hexdigest()


def test_same_seed_same_plays(league):
    assert digest(league) == digest(league)
    assert digest(league, seed=43) != digest(league)


def test_golden_run(league):
    """Fails when the engine or the parameters change. If that was intended, run `python -m sim.tests.test_engine`."""
    want = json.loads(GOLDEN.read_text())
    assert hashlib.sha256(PATH.read_bytes()).hexdigest() == want["params"], "sim/params/league.npz changed"
    assert digest(league) == want["plays"]


# -- building blocks ---------------------------------------------------------------------------------------------

def test_censored_gains_recover_the_real_distribution():
    rng = np.random.default_rng(1)
    gain, room = rng.geometric(0.15, 40000), rng.integers(1, 40, 40000)
    got = tables.censored(np.minimum(gain, room), gain < room)
    for q in (0.25, 0.5, 0.9):
        assert abs(np.quantile(got, q) - np.quantile(gain, q)) <= 1


def test_logit_recovers_known_rates():
    rng = np.random.default_rng(2)
    a, b = rng.integers(0, 3, 60000), rng.integers(0, 2, 60000)
    p = 1 / (1 + np.exp(-(np.array([-1, 0, 1])[a] + np.array([0, 0.8])[b])))
    model = tables.Logit.fit([a, b], rng.random(60000) < p, [3, 2])
    assert np.abs(model.predict(a, b) - p).max() < 0.02


def test_thin_groups_borrow_from_their_parent():
    code, hit = np.r_[np.zeros(1000, int), 1, np.full(1000, 2)], np.r_[np.ones(1000), 0, np.zeros(1000)]
    r = tables.rates(code, hit, 3, k=20, within=[np.array([0, 0, 1])])
    assert r[0] > 0.99 and r[1] > 0.9 and r[2] < 0.01
    t = tables.table(np.r_[np.zeros(100, int), np.ones(3, int), np.full(100, 2)], np.r_[np.full(100, 5), np.full(3, 9), np.full(100, 30)], 3, within=[np.array([0, 0, 1])])
    assert np.median(t[1]) == 5


def test_situations():
    one = lambda f, *a: int(f(*[np.array([x]) for x in a])[0])
    assert one(sit.context, 1, 1500, 0, 50) != one(sit.context, 2, 500, 0, 50)
    assert one(sit.context, 4, 100, 20, 50) != one(sit.context, 4, 100, 10, 50)
    assert one(sit.must_score, 4, 100, -4) == 2 and one(sit.must_score, 4, 200, -4) == 5 and one(sit.must_score, 4, 60, -3) == 6 and one(sit.must_score, 4, 200, -3) == 1 and one(sit.must_score, 4, 200, 3) == 3 and one(sit.must_score, 1, 1000, -20) == 0
    assert one(sit.kneel, 1, 1000, 7, 1, 50, 3) == 0 and one(sit.onside, 4, 100, 3) == 0 and one(sit.onside, 4, 100, -3) > 0
    codes = sit.context(*[x.ravel() for x in np.meshgrid(np.arange(1, 6), np.arange(0, 1801, 20), np.arange(-40, 41), [5, 60, 90])])
    assert codes.min() >= 0 and codes.max() < sit.N_CONTEXT


def test_late_choices_make_sense(league):
    """Ahead with the clock nearly gone, teams kneel. Behind by four on fourth down, they do not kick."""
    n = 4000
    g = gm.Game(league, n, 3)
    g.qtr[:], g.clock[:], g.kick[:], g.off[:], g.yl[:], g.togo[:], g.down[:] = 4, 60, 0, 0, 60, 10, 1
    g.score[0], g.timeouts[1] = 7, 0
    u = np.random.default_rng(1).random((4, n))
    i = np.arange(n)
    choose = lambda: g.choose(i, sit.context(g.qtr, g.clock, g.score[0] - g.score[1], g.yl), u)[0]
    assert np.mean(choose() == gm.KNEEL) > 0.9
    g.score[0], g.score[1], g.down[:], g.yl[:], g.togo[:] = 0, 4, 4, 30, 5
    assert np.mean(choose() <= gm.PASS) > 0.95


def test_uneven_teams_do_not_raise_how_often_rare_things_happen():
    """Shifts that average to zero must leave the average rate of scrambles, sacks and interceptions where it was."""
    from sim.models.tables import scale
    p, shift = np.full(400_000, 0.05), np.random.default_rng(1).normal(0, 0.35, 400_000)
    assert abs(scale(p, shift).mean() - 0.05) < 0.0002 and np.array_equal(scale(p, 0), p)
    assert abs(scale(0.05, 1.0) - 0.0975) < 1e-9 and scale(0.05, -5.0) == 0.01


def test_a_late_timeout_leaves_time_for_a_kick(league):
    """With a timeout in hand and the ball in range, a team does not let the first half run out on an in-bounds play."""
    n = 20000
    g = gm.Game(league, n, 4)
    g.qtr[:], g.clock[:], g.kick[:], g.off[:], g.yl[:], g.togo[:], g.down[:], g.timeouts[:] = 2, 20, 0, 0, 30, 10, 1, 3
    g.step = 0
    g.snap(np.arange(n))
    row = g.log[0]
    called = g.timeouts[0] < 3
    called &= g.qtr == 2
    assert called.sum() > 1000 and np.all(g.clock[called] > 0)
    assert np.mean(g.clock[called] <= 5) > 0.1                 # some let it run down to the last kick
    assert np.all(row["end_clock"] <= 20)


def test_the_last_seconds_of_the_half_are_for_kicking(league):
    n = 4000
    g = gm.Game(league, n, 3)
    g.qtr[:], g.clock[:], g.kick[:], g.off[:], g.yl[:], g.togo[:], g.down[:] = 2, 3, 0, 0, 25, 10, 1
    u = np.random.default_rng(1).random((4, n))
    choose = lambda: g.choose(np.arange(n), sit.context(g.qtr, g.clock, g.score[0] - g.score[1], g.yl), u)[0]
    assert np.mean(choose() == gm.FIELD_GOAL) > 0.85
    g.clock[:] = 60
    assert np.mean(choose() == gm.FIELD_GOAL) < 0.05


def test_overtime_teams_play_for_the_winning_kick(league):
    """Tied after both teams have had the ball, a team in range mostly runs or kicks. On the opening drive it plays on."""
    g, i = in_overtime(league, 4000)
    g.yl[:], g.down[:], g.togo[:] = 15, 3, 8
    u = np.random.default_rng(1).random((4, len(i)))
    choose = lambda: g.choose(i, sit.context(g.qtr, g.clock, g.score[0] - g.score[1], g.yl), u)[0]
    assert np.mean(choose() == gm.FIELD_GOAL) < 0.05
    g.drives[:] = 1
    kind = choose()
    assert np.mean(kind == gm.FIELD_GOAL) > 0.25 and np.mean(kind == gm.PASS) < 0.3


if __name__ == "__main__":
    GOLDEN.write_text(json.dumps({"params": hashlib.sha256(PATH.read_bytes()).hexdigest(), "plays": digest(League())}, indent=1) + "\n")
