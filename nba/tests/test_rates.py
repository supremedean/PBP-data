import numpy as np
import pytest

from nba import features as F, minutes, players, rates
from nba.engine import R
from nba.tests.test_features import game, man
from nba.tests.test_minutes import state

EVEN = np.ones(len(F.STATS) + 1)


def leaf(k, cut, low, high):
    tree = {"tree_structure": {"split_feature": k, "threshold": cut, "left_child": {"leaf_value": low}, "right_child": {"leaf_value": high}}}
    return tuple(np.array(a, float if i in (1, 4) else np.int32) for i, a in enumerate(minutes.flat([tree])))


def test_missing_men_leave_their_volume_behind():
    s, _ = state(gone={2: 2})
    here = {k for k in range(1, 11) if k != 1}
    each = s.volume(1, here)          # man 1 is out: 33 minutes a game at his own rates
    assert each[F.S["two_a"]] == pytest.approx(10) and s.volume(1, set(range(1, 11))).sum() == 0
    f = s.before(game(99, s.last[1]), 1, [man(k) for k in here])[0]
    assert f["absent"] == pytest.approx(each.tolist()) and f["newly_absent"][F.S["two_a"]] == pytest.approx(10 - np.mean([v[F.S["two_a"]] for v in s.absent[1][-5:]]))


def test_facts_line_up_with_their_names():
    s, g = state()
    feats = s.before(g, 1, [man(k) for k in range(2, 11)])
    own = np.array([players.rates(f) for f in feats])
    x = rates.facts(feats, own, EVEN * 1.1, None)
    at = {n: k for k, n in enumerate(rates.FACTS)}
    assert x.shape == (9, len(rates.FACTS)) and len(at) == len(rates.FACTS)
    assert x[0, at["total"]] == 225 and x[0, at["own_ast"]] == pytest.approx(own[0, R["ast"]]) and x[3, at["slow"]] == feats[3]["slow"]
    assert x[0, at["allowed_ast"]] == pytest.approx(1.1) and x[0, at["absent_two_a"]] == pytest.approx(feats[0]["absent"][0]) and x[0, at["team_two"]] == x[5, at["team_two"]]
    assert rates.facts(feats, own, EVEN, 240.)[0, at["total"]] == 240


def test_multipliers_touch_only_their_own_rate_and_stay_in_bounds():
    s, g = state()
    feats = s.before(g, 1, [man(k) for k in range(1, 11)])
    own = np.array([players.rates(f) for f in feats])
    k = rates.FACTS.index("slow")
    trees = {n: leaf(k, 20., 0., .1 if n == "ast" else 0.) for n in rates.RATES} | {"level": dict.fromkeys(rates.RATES, 1.) | {"blk": 9.}, "depth": 1}
    m = rates.multipliers(feats, own, EVEN, 220., trees)
    assert m[0, R["ast"]] == pytest.approx(np.exp(.1)) and m[9, R["ast"]] == 1 and (m[:, R["blk"]] == rates.HIGH).all()
    assert (np.delete(m, [R["ast"], R["blk"]], 1) == 1).all()


def test_the_playoffs_keep_the_old_rates(monkeypatch):
    s, g = state()
    p, rows = players.params(), [man(k) for k in range(1, 11)]
    context = [(t, EVEN, EVEN * 1.2) for t in (1, 2)]
    called = []
    monkeypatch.setattr(players, "multipliers", lambda f, r, *a: called.append(a) or np.ones(np.shape(r)))
    usual, late = (players.teams([({**g, "spread": None, "total": None, "season_type": k}, [(1, rows, s.before(g | {"season_type": k}, 1, rows))] * 2, context)], p)[0] for k in (2, 3))
    assert len(called) == 2 and called[0][1] is None and (usual.threes == 1).all() and (late.threes > 1).all()


def test_more_assists_when_the_league_passes_more(monkeypatch):
    s, g = state()
    assert s.assisted[1] > 0 and s.before(g, 1, [man(1)])[0]["assisted"] == pytest.approx(s.assisted[0] / s.assisted[1]) and F.State().before(g, 1, [man(1)])[0]["assisted"] is None
    monkeypatch.setattr(players, "multipliers", lambda f, r, *a: np.ones(np.shape(r)))
    rows, context = [man(k) for k in range(1, 11)], [(t, EVEN, EVEN) for t in (1, 2)]

    def own(ratio, kind=2):
        game_ = {**g, "spread": None, "total": None, "season_type": kind}
        feats = [f | {"assisted": ratio} for f in s.before(game_, 1, rows)]
        return players.teams([(game_, [(1, rows, feats)] * 2, context)], players.params())[0].rates[0, 0, :5, R["own2"]]
    assert (1 - own(players.ASSISTED * 1.05)) == pytest.approx((1 - own(players.ASSISTED)) * 1.05) and own(None) == pytest.approx(own(players.ASSISTED))
    assert own(players.ASSISTED * 1.05, 3) == pytest.approx(own(None))          # not in the playoffs
