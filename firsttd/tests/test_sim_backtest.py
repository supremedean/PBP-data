"""Counting touchdown scorers out of the simulator's play log."""
import numpy as np
import pytest

from firsttd import sim_backtest as sb
from sim.engine import game as gm


def test_scorers_are_counted_once_per_game_and_in_order():
    TD, BACK, OK = gm.TOUCHDOWN, gm.DEFENSIVE_TOUCHDOWN, gm.COMPLETE
    rows = [(0, 0, gm.RUN, 0, TD, 1), (0, 1, gm.PASS, OK, TD, 0), (0, 0, gm.RUN, 0, TD, 1),        # home slot 1 first and again, away slot 0 by pass
            (1, 0, gm.PASS, gm.INTERCEPTED, BACK, 1), (1, 1, gm.RUN, 0, TD, 1),                    # the away defense, then away slot 1
            (2, 1, gm.KICKOFF, 0, TD, -1),                                                         # a kick returned by the away side
            (3, 0, gm.RUN, 0, 0, 0)]                                                               # nobody
    sim, off, kind, result, scored, player = np.array(rows).T
    on = np.ones((2, 2, 4), bool)
    on[0, 1, 3] = False
    first, own, ever, play, outcome = sb.count({"sim": sim, "off": off, "kind": kind, "result": result, "scored": scored, "player": player}, on, 2, 4)
    # Places: home slots 0 and 1, home unnamed, then the same for the away side.
    assert first.tolist() == [0, .25, 0, 0, 0, 0]
    assert own.tolist() == [0, .25, 0, .25, 0, 0]          # in game 1 the away side's own first was its defense
    assert ever.tolist() == [0, .25, 0, .25, .25, 0]
    assert outcome.tolist() == [.25, 0, 0, 0, 0, .5, .25]
    assert play.tolist() == [1, .75, 1, 1, 1, 1] and first.sum() + outcome[4:].sum() == pytest.approx(1)
