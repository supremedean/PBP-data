from datetime import timedelta

import numpy as np
import pytest

from nba import features as F, minutes, players
from nba.tests.test_features import TIP, game, man


def flat_tree():
    """slow <= 20 gives 10, else new_same <= 12 gives 30, else 34."""
    leaf = lambda v: {"leaf_value": v}
    return {"tree_structure": {"split_feature": 1, "threshold": 20., "left_child": leaf(10.), "right_child": {"split_feature": 16, "threshold": 12., "left_child": leaf(30.), "right_child": leaf(34.)}}}


def test_trees_read_the_way_the_library_does():
    lgb = pytest.importorskip("lightgbm")
    rng = np.random.default_rng(1)
    x = rng.normal(size=(3000, 5))
    m = lgb.train({"objective": "l2", "num_leaves": 9, "verbose": -1, "num_threads": 1}, lgb.Dataset(x, x[:, 0] * 3 + (x[:, 1] > 0)), 30)
    trees = tuple(np.array(a, float if i in (1, 4) else np.int32) for i, a in enumerate(minutes.flat(m.dump_model()["tree_info"])))
    assert np.abs(minutes.run(trees, x, 9) - m.predict(x)).max() < 1e-3


def test_a_small_tree():
    trees = tuple(np.array(a, float if i in (1, 4) else np.int32) for i, a in enumerate(minutes.flat([flat_tree()])))
    x = np.zeros((3, len(minutes.FACTS)))
    x[1:, 1], x[2, 16] = 30, 25
    assert minutes.run(trees, x, 2).tolist() == [10, 30, 34]


def state(played=6, gone=()):
    """Ten men who played `played` games for team 1, 1 to 5 the most. `gone` maps a man to how many of the last games he missed."""
    s = F.State()
    for i in range(played):
        rows = [man(k, minutes=33. if k <= 5 else 15.) for k in range(1, 11) if i < played - dict(gone).get(k, 0)]
        s.add(game(i, TIP + timedelta(days=2 * i)), [(1, rows), (2, [man(100 + k) for k in range(10)])])
    return s, game(99, TIP + timedelta(days=2 * played))


def test_facts_tell_a_new_absence_from_an_old_one_and_know_who_is_back():
    s, g = state(gone={2: 2})
    here = {f["player"]: f for f in s.before(g, 1, [man(k) for k in range(2, 11)])}          # 1 is newly out, 2 is back after two games
    assert here[6]["new_same"] == pytest.approx(33) and here[6]["old_same"] == 0 and here[6]["back_same"] == pytest.approx(33)
    assert here[2]["own_away"] == 2 and here[2]["back_same"] == 0 and here[3]["own_away"] == 0 and here[3]["rank"] < 5 <= here[8]["rank"]
    old = s.before(g, 1, [man(k) for k in (1, *range(3, 11))])          # 2 is still out
    assert old[-1]["old_same"] == pytest.approx(33) and old[-1]["new_same"] == 0
    assert set(minutes.FACTS) <= set(old[0])


def test_the_line_is_seen_from_each_side():
    s, g = state()
    one, two = (s.before(g | {"spread": -7.5}, t, [man(k) for k in range(1, 11)])[0] for t in (g["home_id"], g["away_id"]))
    assert (one["favored"], two["favored"], one["gap"]) == (7.5, -7.5, 7.5) and s.before(g | {"spread": None}, 1, [man(1)])[0]["gap"] == 6


def test_a_doubtful_man_is_out_for_his_teammates_only():
    s, g = state()
    rows = [man(k) for k in range(1, 11)]
    facts = {k: {"chance": .05 if k == 1 else 1., "status": None} for k in range(1, 11)}
    found = s.expected(g, 1, rows, facts)
    assert [f["player"] for f in found] == list(range(1, 11)) and "status" not in found[0]
    assert found[5]["new_same"] == pytest.approx(33) and found[0]["new_same"] == 0 and found[0]["chance"] == .05
    assert s.expected(g, 1, rows, {k: {"chance": .55 if k == 1 else 1.} for k in range(1, 11)})[5]["new_same"] == 0


def test_the_bench_gains_when_a_regular_is_newly_out():
    s, g = state()
    p = players.params()
    everyone, short = ({f[k]["player"]: x for k, x in zip(keep, m)} for f in (s.before(g, 1, [man(k) for k in range(a, 11)]) for a in (1, 2)) for keep, m, *_ in [players.side(f, p)])
    assert all(short[k] > everyone[k] for k in range(6, 11)) and sum(short[k] - everyone[k] for k in range(6, 11)) > sum(short[k] - everyone[k] for k in range(2, 6))
