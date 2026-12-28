"""What teams play for: tiebreakers against real seasons, and what is settled before the last weeks."""
import json
from pathlib import Path

import pytest

from sim import stakes

REAL = json.loads((Path(__file__).parent / "data" / "standings.json").read_text(encoding="utf-8"))


def until(year, week):
    games = REAL[year]["games"]
    return tuple(tuple(g[1:]) for g in games if g[0] < week), tuple((g[0], g[1], g[2], 0.) for g in games if g[0] >= week)


@pytest.mark.parametrize("year,spots", [("2008", 6), ("2023", 7), ("2025", 7)])
def test_seeds_match_the_real_ones(year, spots):
    seeds, picks = stakes.Table([g[1:] for g in REAL[year]["games"]]).settle().seeds(spots)
    assert seeds == REAL[year]["seeds"]
    assert sorted(picks.values()) == list(range(1, 33 - 2 * spots)) and not set(picks) & set(seeds)


def test_settled_seeds_of_2023(monkeypatch):
    monkeypatch.setattr(stakes, "FLIPS", 250)
    monkeypatch.setattr(stakes, "SIMS", 60)
    stakes.outlook.cache_clear()
    done, left = until("2023", 18)
    seen = stakes.outlook(done, left, 18)
    stakes.outlook.cache_clear()
    place = {t: stakes.group(o["can"]) for t, o in seen.items()}
    # Baltimore and San Francisco had the first seeds, Kansas City the third and Cleveland the fifth.
    assert {t for t, p in place.items() if p == "locked"} == {"BAL", "SF", "KC", "CLE"}
    assert place["MIA"] == place["BUF"] == "open" and place["NE"] == place["CAR"] == "out"
    assert seen["MIA"]["can_win"] == {2} and 0 not in seen["MIA"]["can"]
    assert all(REAL["2023"]["seeds"].get(t, 0) in o["can"] for t, o in seen.items())


def test_groups():
    assert [stakes.group(x) for x in ({0}, {0, 7}, {3}, {1, 2}, {2, 3}, {5, 6, 7}, {4, 5})] == ["out", "open", "locked", "open", "minor", "minor", "open"]


def test_expected_margins_and_early_weeks():
    done, left = until("2025", 18)
    level, edge = stakes.ratings(done)
    assert abs(sum(level.values())) < 1e-6 and -3 < edge < 6
    assert stakes.build(None, {"game_type": "WC"}) is None


def test_who_may_rest(monkeypatch):
    side = lambda can, settled=None: {"can": can, "settled": settled}
    says = lambda **x: monkeypatch.setattr(stakes, "build", lambda view, g: {"week": 18, "last": 18, **x})
    says(home=side([1]), away=side([0]))
    assert stakes.resting(None, {}) == ["home"]
    says(home=side([1, 2], .9), away=side([5, 6]))         # one game still to play before it
    assert stakes.resting(None, {}) == ["home", "away"]
    says(home=side([1, 2], .3), away=side([0, 7]))
    assert stakes.resting(None, {}) == []
    says(week=17, home=side([1]), away=side([5, 6]))
    assert stakes.resting(None, {}) == []
    monkeypatch.setattr(stakes, "build", lambda view, g: None)
    assert stakes.resting(None, {}) == []
