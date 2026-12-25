"""The team model: probabilities that add up, sensible directions, and the drive walk against brute force."""
import numpy as np
import polars as pl
import pytest

from firsttd import team as tm
from firsttd.fit import Softmax, blend, paired
from firsttd.store import END_OF_HALF, ENDS, FIELD_GOAL, GIVE, OPP_TD, PASS_TD, PUNT, ROOT, RUSH_TD
from sim.ingest.store import Store
from sim.timeutil import pregame

NS = len(tm.STARTS)


def made_up(seed=3, kick_td=0.12):
    """A small league with every kind of ending, common enough for random sims to measure. The sides, and a side's first drive
    and later ones, are far apart, so mixing them up shows."""
    rng = np.random.default_rng(seed)
    t = tm.DriveTables(seconds=np.zeros((2, len(ENDS), 3, tm.LONGEST)), after=rng.dirichlet(np.ones(NS), (len(ENDS), NS)), kickoff=rng.dirichlet(np.ones(NS)), kick_td=kick_td)
    t.seconds[..., :28] = rng.dirichlet([0.1] + [1.0] * 27, (2, len(ENDS), 3))
    chance = rng.dirichlet([1.0, 1.4, 0.4, 1.8, 3.5, 1.5, 0.2], (1, 2, 2, tm.BINS, NS))
    for side, fresh, more in ((0, 0, 0.1), (0, 1, 1.6), (1, 0, 1.6), (1, 1, 0.1)):
        chance[:, side, fresh, ..., [RUSH_TD, PASS_TD]] *= more
    chance /= chance.sum(-1, keepdims=True)
    return t, chance


def play_out(t, chance, home_first, stop, sims, seed):
    """The same rules, one drive at a time with dice."""
    rng = np.random.default_rng(seed)
    pick = lambda p: min(int(np.searchsorted(np.cumsum(p), rng.random() * p.sum(), side="right")), len(p) - 1)
    score, none, opening, q1, by_drive = np.zeros((2, 3)), 0, np.zeros(2), 0, np.zeros(tm.MAX_DRIVES)
    counts = lambda s: stop is None or s == stop
    for _ in range(sims):
        opener = 0 if rng.random() < home_first else 1
        done = False
        for half in (0, 1):
            side, left, n, kick, start = opener if half == 0 else 1 - opener, tm.BINS, 0, True, None

            def record(who, kind):
                nonlocal q1, done
                score[who, kind] += 1
                by_drive[min(n, tm.MAX_DRIVES - 2) if half == 0 else -1] += 1
                q1 += half == 0 and left >= tm.BINS // 2
                done = True

            while not done and left > 0:
                if kick:
                    tries = 0
                    while tries < 2 and rng.random() < t.kick_td:
                        tries += 1
                        if counts(side):
                            record(side, 2)
                            break
                        side = 1 - side
                    if done:
                        break
                    start, kick = pick(t.kickoff), False
                e = pick(chance[side, 0 if half == 0 and n < 2 else 1, left - 1, start])
                if e == END_OF_HALF:
                    break
                left -= pick(t.seconds[int(left <= tm.LATE), e, min(start // 4, 2), :min(left + 1, tm.LONGEST)])
                if e in (RUSH_TD, PASS_TD, OPP_TD):
                    who = 1 - side if e == OPP_TD else side
                    if counts(who):
                        record(who, 2 if e == OPP_TD else e)
                        opening[side] += half == 0 and n == 0 and e != OPP_TD and side == opener
                        break
                    side, kick = 1 - who, True
                elif e == FIELD_GOAL:
                    side, kick = 1 - side, True
                else:
                    side, start = 1 - side, pick(t.after[e, start])
                n += 1
            if done:
                break
        none += not done
    return {"score": score / sims, "none": none / sims, "opening": opening / sims, "q1": q1 / sims, "drive": by_drive / sims}


@pytest.mark.parametrize("stop", [None, 0, 1])
def test_walk_matches_brute_force(stop):
    t, chance = made_up()
    exact, sims = tm.walk(chance, t, [0.4], stop), 30_000
    rough = play_out(t, chance[0], 0.4, stop, sims, seed=11)
    for key in ("score", "none", "opening", "q1", "drive"):
        p = np.asarray(exact[key][0])
        assert np.all(np.abs(p - rough[key]) <= 4.5 * np.sqrt(p * (1 - p) / sims) + 2e-4), key


@pytest.mark.parametrize("stop", [None, 0, 1])
def test_walk_loses_nothing(stop):
    t, chance = made_up(5)
    w = tm.walk(chance, t, [0.7], stop)
    total = w["score"].sum() + w["none"].sum()
    assert total == pytest.approx(1, abs=1e-6)
    assert w["drive"].sum() == pytest.approx(w["score"].sum(), abs=1e-9)
    assert stop is None or w["score"][0, 1 - stop].sum() == 0


def test_second_half_kickoff_goes_to_the_other_side():
    """Nobody can score before halftime here, and every second-half drive is a touchdown, so the kicking side scores first."""
    t, _ = made_up(kick_td=0.0)
    chance = np.zeros((1, 2, 2, tm.BINS, NS, len(ENDS)))
    chance[:, :, 0, ..., END_OF_HALF] = 1
    chance[:, :, 1, ..., RUSH_TD] = 1
    w = tm.walk(chance, t, [1.0])
    assert w["score"][0, 1, 0] == pytest.approx(1) and w["score"][0, 0].sum() == 0


@pytest.mark.parametrize("length,inside", [(15, 1), (16, 0)])
def test_first_quarter_ends_at_fifteen_minutes(length, inside):
    """The first drive is a field goal and the second a touchdown, each taking exactly `length` half-minutes."""
    t, _ = made_up(kick_td=0.0)
    t.seconds = np.full_like(t.seconds, 1e-12)               # a drive that cannot fit in the time left still needs some length
    t.seconds[..., length] = 1
    chance = np.zeros((1, 2, 2, tm.BINS, NS, len(ENDS)))
    chance[:, 0, ..., FIELD_GOAL] = chance[:, 1, ..., RUSH_TD] = 1
    w = tm.walk(chance, t, [1.0])
    assert w["score"][0, 1, 0] == pytest.approx(1) and w["q1"][0] == pytest.approx(inside, abs=1e-6) and w["drive"][0, 1] == pytest.approx(1)


def test_softmax_recovers_probabilities_and_blend_sums():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(6000, 2))
    p = np.exp(x @ [[1, 0, -1], [0, 0.5, 0]])
    p /= p.sum(1, keepdims=True)
    y = (rng.random(6000)[:, None] > p.cumsum(1)).sum(1)
    q = Softmax(3, 1.0).fit(x, y).predict(x)
    assert np.abs(q - p).mean() < 0.02
    assert np.allclose(blend(p, q, 0.3).sum(1), 1) and np.allclose(blend(p, q, 1.0), p)
    mean, low, high = paired(rng.normal(0.5, 1, 500))
    assert low < mean < high


def test_receive_rates_change_who_receives():
    d = {"Receiver": 0.7, "Deferrer": 0.3}
    assert tm.receives(d, "Receiver", "Deferrer") > 0.8 > 0.5 > tm.receives(d, "Deferrer", "Receiver")
    assert tm.receives(d, "New", "Newer") == pytest.approx(0.5)


# -- on the real store -------------------------------------------------------------------------------------------------

real = pytest.mark.skipif(not (ROOT / "drives.parquet").exists(), reason="no local store")


@pytest.fixture(scope="module")
def fitted():
    store = Store(root=ROOT)
    s = tm.slate(store, 2025, 10)
    view = store.view(pregame(s["kickoff"].min()))
    return store, view, tm.TeamModel().fit(view), s


def game(home=24.0, away=21.0, **kw):
    return {"game_id": "none", "home_team": "KC", "away_team": "DEN", "home_total": home, "away_total": away, **kw}


@real
def test_everything_adds_up(fitted):
    _, view, model, s = fitted
    for p in model.predict(view, s.to_dicts()):
        g, club = np.array(p["game"]), {k: np.array(v) for k, v in p["team"].items()}
        assert g.min() > 0 and g.sum() == pytest.approx(1, abs=1e-9)
        for side, idx in (("home", [0, 1, 4]), ("away", [2, 3, 5])):
            assert club[side].sum() == pytest.approx(1, abs=1e-9) and club[side].min() > 0
            assert np.all(g[idx] <= club[side][:3] + 1e-12)
            assert p["opening"][side] < g[idx].sum()
        assert g[6] <= min(club["home"][3], club["away"][3])
        assert sum(d["p"] for d in p["drives"]) < 1 - g[6] and 0 < p["q1"] < 1 - g[6]


@real
def test_equal_teams_are_symmetric(fitted):
    """Apart from home field, which is switched off here."""
    _, view, _, _ = fitted
    model = tm.TeamModel(tm.Settings(columns=tuple(c for c in tm.SHIPPED if c != "home"))).fit(view)
    a = model.arrays(view, [game(22, 22), game(27, 20), game(20, 27)])
    d = a["drive"]
    swap = [2, 3, 0, 1, 5, 4, 6]
    assert np.allclose(d[0], d[0][swap], atol=1e-9) and np.allclose(d[1], d[2][swap], atol=1e-9)


@real
def test_higher_totals_mean_more_scoring(fitted):
    _, view, model, _ = fitted
    a = model.arrays(view, [game(h, 21) for h in (14, 18, 22, 26, 30)] + [game(16, 16), game(28, 28)])
    home = a["game"][:5, :2].sum(1)
    assert np.all(np.diff(home) > 0) and np.all(np.diff(a["home"][:5, 3]) < 0)
    assert a["game"][5, 6] > a["game"][6, 6]


@real
def test_receiving_first_helps(fitted):
    _, view, model, _ = fitted
    c = model._chances([game()], None)
    first, second = (tm.walk(c, model.tables, [p])["score"][0, 0].sum() for p in (1.0, 0.0))
    assert first > second + 0.05


@real
def test_later_games_never_reach_the_fit(fitted):
    store, view, model, s = fitted
    late = pl.col("as_of") > view.at
    changed = Store({n: store.table(n).with_columns(pl.when(late).then(pl.lit(6).cast(t)).otherwise(pl.col(c)).alias(c) for c, t in store.table(n).schema.items()
                                                    if c in ("end", "seconds", "start", "spread_line", "total_line", "returned", "qtr") and t.is_numeric())
                     for n in ("drives", "kickoffs", "first", "lines", "schedule", "coaches", "touchdowns")})
    v, games = changed.view(view.at), s.head(2).to_dicts()
    again, before = tm.TeamModel().fit(v).arrays(v, games), model.arrays(view, games)
    assert all(np.allclose(again[k], before[k], atol=1e-9) for k in before)
