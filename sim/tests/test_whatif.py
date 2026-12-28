"""Numbers for any two teams: the split of simulated points, and what the page works out from the file."""
import numpy as np

from sim import whatif

TEAMS = ["A", "B", "C", "D", "E", "F"]


def test_the_split_finds_what_players_add():
    more, gives = np.array([-2., 0, 1, 0, .5, .5]), np.array([.5, 0, 0, -.5, 0, 0])
    at, expect = {t: i for i, t in enumerate(TEAMS)}, lambda h, a: (24., 21.)
    rows = [(h, a, 24 + more[at[h]] + gives[at[a]], 21 + more[at[a]] + gives[at[h]], .6) for k in range(1, 6) for h, a in whatif.sample(k, TEAMS)]
    off, dfn = whatif.split(rows, TEAMS, expect)
    for h in range(6):
        for a in range(6):
            assert h == a or abs(off[h] + dfn[a] - more[h] - gives[a]) < .1


def test_every_team_is_home_and_away_once_a_round():
    pairs = whatif.sample(2, TEAMS)
    assert sorted(h for h, _ in pairs) == sorted(a for _, a in pairs) == TEAMS and all(h != a for h, a in pairs)


def test_a_pair_from_the_file():
    file = {"base": 22., "home": 2., "spread": 12., "teams": {"A": {"off": 3., "def": -1.}, "B": {"off": 0., "def": 1.}}}
    x, y = whatif.price(file, "A", "B"), whatif.price(file, "B", "A")
    assert (x["home"], x["away"], x["line"], x["total"]) == (27., 20., -7., 47.) and .7 < x["win"] < .75
    assert (y["home"], y["away"], y["line"]) == (22., 25., 3.)
    even = whatif.price(file, "A", "B", neutral=True)
    assert even["line"] == -5 and abs(even["win"] + whatif.price(file, "B", "A", neutral=True)["win"] - 1) < 1e-9


def test_the_winner_curve_is_fitted_to_the_games():
    from math import erf
    rows = [("A", "B", 20 + g, 20, .5 + .5 * erf(g / 12.5 / 2 ** .5)) for g in range(-14, 15)]
    assert abs(whatif.spread_of(rows) - 12.5) < .06
