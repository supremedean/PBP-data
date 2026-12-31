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


def test_recent_games_are_counted_without_the_playoffs():
    s, g = state()
    p, f = s.players[1], s.before(g, 1, [man(1)])[0]
    assert f["windows"][0][0] == pytest.approx(sum(m for m, *_ in list(p.past)[-5:])) and f["windows"][3][0] >= f["windows"][0][0]
    x = dict(zip(rates.FACTS, rates.facts([f], [players.rates(f)], EVEN, None)[0]))
    own = players.rates(f)[R["two"]]
    assert x["last5_two"] == pytest.approx((f["windows"][0][1 + F.S["two_a"]] + rates.STEADY * own) / (f["windows"][0][0] + rates.STEADY) / own)
    n = len(p.past)
    s.add(game(98, g["tip"]) | {"season_type": F.PLAYOFFS}, [(1, [man(1)]), (2, [man(11)])])
    assert len(p.past) == n
    new = rates.facts([s.before(g, 1, [man(77)])[0]], [players.rates(f)], EVEN, None)[0]
    assert new[-len(rates.RATES) * 4:] == pytest.approx(1)          # nothing seen yet: his usual rate


def points(level):
    return {"points": leaf(0, 1e9, 0., 0.), "level": {"points": level}, "depth": 1}


def test_points_move_shooting_and_not_the_free_throws():
    s, g = state()
    feats = s.before(g, 1, [man(k) for k in range(1, 11)])
    own = np.array([players.rates(f) for f in feats])
    trees = {n: leaf(0, 1e9, 0., 0.) for n in rates.RATES} | {"level": dict.fromkeys(rates.RATES, 1.), "depth": 1}
    m = rates.multipliers(feats, own, EVEN, 220., (trees, points(1.05)))
    assert sum(rates.scored(own * m)) == pytest.approx(1.05 * sum(rates.scored(own))) and (np.delete(m, [R["fg2"], R["fg3"]], 1) == 1).all()
    assert (rates.multipliers(feats, own, EVEN, 220., (trees, points(3.)))[:, R["fg2"]] == rates.HOT).all()
    v = feats[0]["sums"]          # his points a minute at his own rates, before they are pulled toward his position
    raw = players.rates(feats[0], prior=dict.fromkeys(players.PRIOR, 0.), shots=dict.fromkeys(players.SHOTS, 0.))
    assert rates.scored([raw])[1][0] == pytest.approx(.97 * v[F.S["fta"]] / feats[0]["evidence"])          # he has missed none, and .97 is the most anyone gets


def test_multipliers_touch_only_their_own_rate_and_stay_in_bounds():
    s, g = state()
    feats = s.before(g, 1, [man(k) for k in range(1, 11)])
    own = np.array([players.rates(f) for f in feats])
    k = rates.FACTS.index("slow")
    trees = {n: leaf(k, 20., 0., .1 if n == "ast" else 0.) for n in rates.RATES} | {"level": dict.fromkeys(rates.RATES, 1.) | {"blk": 9.}, "depth": 1}
    m = rates.multipliers(feats, own, EVEN, 220., (trees, points(1.)))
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


def test_steals_follow_the_league(monkeypatch):
    s, g = state()
    average, five = np.array(players.params()["average"]), s.before(g, 1, [man(1)])[0]["league_five"]
    assert five == pytest.approx(5 * s.league[0][:, F.S["stl"]].sum() / s.league[1].sum())
    level = lambda stl, tov, f=average[R["stl"]]: players.steals({"league_lately": [stl, tov], "league_five": f}, average)
    assert level(10, 20) == 1 and level(.6 * players.STEALS * 2800, 2800) == pytest.approx(1)          # too few games to say, and just what the engine expects
    assert level(1.1 * .6 * players.STEALS * 2800, 2800) == pytest.approx(1.1 ** 1.25) and level(100, 2800) == pytest.approx(.8 ** 1.25)          # never more than a fifth
    assert level(1700, 2800, 1.1 * average[R["stl"]]) == pytest.approx(level(1700, 2800) / 1.1)          # the players' own rates know it already
    monkeypatch.setattr(players, "multipliers", lambda f, r, *a: np.ones(np.shape(r)))
    rows, context = [man(k) for k in range(1, 11)], [(t, EVEN, EVEN) for t in (1, 2)]

    def made(stl, kind=2):
        game_ = {**g, "spread": None, "total": None, "season_type": kind}
        feats = [f | {"league_lately": [stl, 2800]} for f in s.before(game_, 1, rows)]
        return players.teams([(game_, [(1, rows, feats)] * 2, context)], players.params())[0].rates[0, 0, :5]
    more = made(1800) / made(1700)
    assert more[:, R["stl"]] == pytest.approx((18 / 17) ** 1.25) and np.delete(more, R["stl"], 1) == pytest.approx(1) and (made(1800, 3) == made(1700, 3)).all()          # not in the playoffs


def test_the_league_level_leaves_the_playoffs_out():
    s, g = state()
    before = s.lately.copy()
    s.add(game(98, g["tip"]) | {"season_type": F.PLAYOFFS}, [(1, [man(1)]), (2, [man(11)])])
    assert (s.lately == before).all()
    s.add(game(97, g["tip"]), [(1, [man(1)]), (2, [man(11)])])
    assert s.lately == pytest.approx(before * F.LEAGUE + 2)
