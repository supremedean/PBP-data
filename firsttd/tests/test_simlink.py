"""Reading the simulator's play log, and the agreement test."""
import json

import numpy as np
import pytest

from firsttd import simlink as sl
from sim.engine import game as gm


def log(*rows):
    """Rows are (sim, step, side with the ball, kind, scored, quarter), and may come in any order."""
    a = np.array([r[:6] for r in rows])
    return {"sim": a[:, 0], "step": a[:, 1], "off": a[:, 2], "kind": a[:, 3], "scored": a[:, 4], "qtr": a[:, 5]}


TD, BACK, FG = gm.TOUCHDOWN, gm.DEFENSIVE_TOUCHDOWN, gm.THREE


def test_first_touchdown_from_a_log():
    l = log((0, 0, 0, gm.KICKOFF, 0, 1), (0, 1, 0, gm.RUN, 0, 1), (0, 2, 0, gm.FIELD_GOAL, FG, 1), (0, 3, 1, gm.KICKOFF, 0, 1), (0, 4, 1, gm.PASS, TD, 2), (0, 5, 0, gm.KICKOFF, 0, 2), (0, 6, 0, gm.RUN, TD, 2),
            (1, 0, 1, gm.KICKOFF, TD, 1),                                            # opening kick returned by the away side
            (2, 0, 0, gm.KICKOFF, 0, 1), (2, 1, 0, gm.PASS, BACK, 1),                 # interception returned by the away side
            (3, 0, 0, gm.KICKOFF, 0, 1), (3, 1, 0, gm.SCRAMBLE, TD, 1),
            (4, 0, 1, gm.KICKOFF, 0, 1), (4, 1, 1, gm.FIELD_GOAL, FG, 1))
    f = sl.frequencies(l, 5)
    assert dict(zip(sl.OUTCOMES, np.round(np.array(f["game"]) * 5).astype(int))) == {"home_rush": 1, "home_pass": 0, "away_rush": 0, "away_pass": 1, "home_dst": 0, "away_dst": 2, "none": 1}
    assert sum(f["game"]) == pytest.approx(1) and all(sum(v) == pytest.approx(1) for v in f["team"].values())
    assert f["team"]["home"][0] == pytest.approx(2 / 5)                              # sims 0 and 3
    assert f["opening"] == {"home": pytest.approx(1 / 5), "away": 0} and f["receives"] == pytest.approx(3 / 5) and f["q1"] == pytest.approx(3 / 5)
    assert [d["p"] for d in f["drives"][:2]] == pytest.approx([3 / 5, 1 / 5])
    assert f["error"][0] == pytest.approx(np.sqrt(0.2 * 0.8 / 5)) and sl.scorers(l, 5) == {}
    order = np.random.default_rng(0).permutation(len(l["sim"]))
    assert sl.frequencies({k: v[order] for k, v in l.items()}, 5) == f


def test_scorers_are_read_when_the_log_has_them():
    l = log((0, 0, 0, gm.KICKOFF, 0, 1), (0, 1, 0, gm.RUN, TD, 1), (0, 2, 1, gm.KICKOFF, 0, 1), (0, 3, 1, gm.PASS, TD, 1), (0, 4, 0, gm.KICKOFF, 0, 1), (0, 5, 0, gm.RUN, TD, 1), (1, 0, 0, gm.KICKOFF, 0, 1), (1, 1, 0, gm.RUN, 0, 1))
    l["scorer"] = np.array(["", "A", "", "B", "", "A", "", ""], dtype=object)
    assert sl.scorers(l, 2) == {"A": (0.5, 0.5, 0.5), "B": (0.0, 0.5, 0.5)}


def test_gate_is_shut_until_the_simulator_says_it_passed(tmp_path):
    f = tmp_path / "backtest.json"
    assert not sl.ready(f)
    for text, want in (('{"passed": false}', False), ('{"passed": "yes"}', False), ("not json", False), ("[1]", False), ('{"passed": true}', True)):
        f.write_text(text)
        assert sl.ready(f) is want


def test_reconciliation_limits():
    base = {"game": [0.2, 0.25, 0.2, 0.28, 0.02, 0.02, 0.03]}
    near = {"game": [0.21, 0.255, 0.19, 0.275, 0.02, 0.02, 0.03]}
    far = {"game": [0.23, 0.25, 0.17, 0.28, 0.02, 0.02, 0.03]}
    assert sl.reconcile(base, near) == [] and len(sl.reconcile(base, far)) == 2
    p = {"a": (0.10, 0.18, 0.45), "b": (0.01, 0.02, 0.06)}
    assert sl.reconcile(base, near, p, {"a": (0.122, 0.2, 0.455), "b": (0.019, 0.02, 0.06)}) == []     # 20% of 12%, and 1 point
    assert len(sl.reconcile(base, near, p, {"a": (0.14, 0.2, 0.45), "b": (0.01, 0.02, 0.06)})) == 1
    assert len(sl.reconcile(base, near, p, {"a": (0.10, 0.18, 0.48), "b": (0.01, 0.02, 0.06)})) == 1
    assert len(sl.reconcile(base, near, p, {"a": (0.10, 0.18, 0.45)})) == 1                            # b is missing: 6% anytime


def test_simulator_first_touchdowns_look_like_real_ones():
    """Two average clubs. Wide limits: this catches a broken link, not a small bias."""
    f = sl.simulate(8000, 1)
    assert f == sl.simulate(8000, 1)
    pred = sl.as_prediction("G", f)
    assert set(pred) >= {"game_id", "game", "team", "opening", "drives", "q1", "receives"} and json.dumps(pred)
    s, r = sl.pooled(f), sl.actual()
    assert abs(s["rush"] - r["rush"]) < 0.06 and abs(s["pass"] - r["pass"]) < 0.06 and abs(s["return"] - r["return"]) < 0.025 and s["none"] < 0.01
    a = sl.club_chances(f["game"])
    assert abs(a["home"] - a["away"]) < 0.04                                         # equal clubs, no home edge
    assert sum(f["opening"].values()) == pytest.approx(0.25, abs=0.05)
