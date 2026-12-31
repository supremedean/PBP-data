"""First basket and double-double chances: they add up, use only the past, and are settled the way DraftKings does it."""
import json

import numpy as np
import pytest

from nba import double, feed, first, sample
from nba.engine import BOX, B

FIT = json.loads(first.PATH.read_text())


@pytest.fixture(scope="module")
def files():
    return [f[0] for f in sample.files(1500)]


def test_someone_always_makes_the_first_basket(files):
    for d in files:
        x = [p["first_basket"] for p in d["players"] if "first_basket" in p]
        assert sum(v["p"] * v["starts"] for v in x) == pytest.approx(1, abs=.03)
        assert all(.01 < v["p"] < .4 for v in x)
    named = [p for p in files[0]["players"] if "first_basket" in p]
    assert files[0]["meta"]["lineups"] and len(named) == 10 and all(p["first_basket"]["starts"] > .98 for p in named)


def test_the_past_moves_the_chances_the_right_way():
    five = np.arange(5)[None]
    x = {"tried": np.full(5, .4), "made": np.full(5, .2), "seen": np.zeros((5, 4)), "rating": np.array([0, 0, 0, 0, 1.]), "order": np.array([0, 0, 0, 0, 1000.])}
    assert first.shares(x, five, FIT["share"])[0] == pytest.approx([.2] * 5)
    x["seen"] = np.array([[60, 120, 480, 24], *[[60, 90, 480, 9]] * 4], float)
    s = first.shares(x, five, FIT["share"])[0]
    assert s[0] > .25 and s.sum() == pytest.approx(1)
    assert first.tip(x, five)[0] == 1  # the center jumps
    assert first.home_first(1., -3., FIT["side"]) > first.home_first(0., -3., FIT["side"]) > first.home_first(0., 6., FIT["side"])


def test_tips_and_starts_are_remembered():
    h = first.History()
    for _ in range(10):
        h.add([[1, 2, 3, 4, 5], [6, 7, 8, 9, 10]], {"firsts": {1, 6}, "shots": {1: 3, 2: 1}, "tip": (5, 10)})
    assert h.rating(5) > .5 and h.rating(10) == pytest.approx(-h.rating(5)) and h.starts[1][3] > h.starts[2][3] == 0
    again = first.History(json.loads(json.dumps(h.saved())))
    assert again.starts[1] == pytest.approx(h.starts[1], abs=.01) and again.rating(5) == pytest.approx(h.rating(5), abs=.001)


def test_double_doubles_count_two_of_five_stats():
    box = np.zeros((100, len(BOX)), int)
    box[:50, [B["PTS"], B["REB"]]] = 10
    box[50:, B["PTS"]] = 40  # one stat is not enough, however high
    p = double.params()
    assert double.own(box, p | {"own": [0, 1]}) == pytest.approx(.5)
    mine, book = .5, double.book(300, p)
    assert book < .25 and double.shown(mine, None, p) == mine and book < double.shown(mine, 300, p) < (mine + book) / 2
    assert double.book(-300, p) > double.book(-150, p) > double.book(200, p)


def test_prices_reach_the_file(files):
    assert all(p[k]["price"] is None for p in files[0]["players"] for k in ("first_basket", "double_double") if k in p)
    priced = [p for p in files[1]["players"] if p.get("first_basket", {}).get("price")]
    assert len(priced) >= 9 and any(p["double_double"]["price"] == 280 for p in files[1]["players"] if "double_double" in p)


def test_reading_draftkings(monkeypatch):
    item = lambda name, who, price: {"type": {"name": name}, "athlete": {"$ref": f"http://x/seasons/2027/athletes/{who}?lang=en"}, "odds": {"american": {"value": price}}}
    monkeypatch.setattr(feed, "ask", lambda url: {"items": [item("First Basket", 5, "+546"), item("To Record a Double Double", 5, "-209"), item("To Record a Double Double", 6, "EVEN"), item("First Basket", 7, "OFF"), item("Total Points", 5, "+100")]})
    assert feed.specials(1) == {"first": {5: 546}, "double": {5: -209, 6: 100}}

    def missing(url):
        raise OSError("404")
    monkeypatch.setattr(feed, "ask", missing)
    assert feed.specials(1) == {"first": {}, "double": {}}


def test_a_man_who_took_over_a_starting_place_is_the_likely_starter():
    (x, _, _, _, extras), = [g for g in sample.games() if not any("first" in f for _, _, feats in g[0][1] for f in feats)]
    from nba import players
    from nba.project import simulate
    game, sides, context = x
    man = sides[0][2][0]["player"]          # he always started; now he comes off the bench, and the sixth man has his place
    other = sides[0][2][5]["player"]
    changed = [f | ({"last_start": 0., "run": 5., "run_before": 0.} if f["player"] == man else {"last_start": 1., "run": 5., "run_before": 0., "started": .8} if f["player"] == other else {}) for f in sides[0][2]]
    sim, who = simulate([x], players.params(), 3, 1500, trials=(100,))
    before, after = (first.of_sim(sim, 0, who, [(sides[0][0], sides[0][1], feats), sides[1]], -4.5, extras["starts"]) for feats in (sides[0][2], changed))
    assert after[man][1] < before[man][1] - .1 and after[other][1] > before[other][1] + .2
    for c in (before, after):
        assert sum(p * s for p, s in c.values()) == pytest.approx(1, abs=.001) and sum(s for _, s in c.values()) == pytest.approx(10, abs=.001)
